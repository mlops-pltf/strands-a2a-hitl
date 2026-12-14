# Human-in-the-Loop Across a Chain of A2A Agents

### Any agent at any depth can ask the user: the question climbs, the answer comes down

In [part 1](https://medium.com/@saumalya75/human-in-the-loop-for-strands-agents-pausing-on-an-mcp-tool-10d03d25c11c), a booker agent learned to ask its user a question. Its tools live on an MCP server; when one returns an **input request** (`{"status": "input_required", "question": ...}`), a wrapper around the tool, **`PausableTool`**, pauses the agent. The agent's A2A task becomes `input-required`, the user answers, and the wrapper calls the tool again with `answer`. On the way we saved results across resumes, named each round's interrupt, hid `answer` from the model, and replaced the task's text each turn.

That works when the user talks to the booker. But in a real system the user talks to a **planner**. The planner consults the booker through an MCP tool, `ask_agent`, which sends the booker an A2A message.

![The booker's question has to reach a user it doesn't talk to](diagrams/p2-01-setup.png)

Now the booker asks "Which date?", and the user is two hops away. Let's get the question up, and the answer back down, without either agent's model getting involved.

---

## Step 1: What `ask_agent` gets back

Here's a plain `ask_agent`: send the question, return the answer.

```python
@server.tool()
def ask_agent(agent: str, question: str) -> dict:
    reply = send_message(agent, question)         # A2A message/send; returns the task
    return {"agent": agent, "answer": text_in(reply)}
```

(`send_message` posts a JSON-RPC `message/send` to the agent's A2A endpoint: text or data parts, optionally on an existing context and task. `text_in` joins the text of the task's artifacts.)

When the booker pauses, the task it returns isn't `completed`. It's `input-required`, with the booker's question in its status message. A plain `ask_agent` either reports an empty answer or fails: "booker did not answer".

![A paused peer looks like a failure, until it's read as an input request](diagrams/p2-02-failure.png)

Here's the trick: **a paused peer is just another input request.** `ask_agent` returns the booker's question as its own, with a **resume handle**: everything needed to answer that one waiting task later.

```python
if reply["status"]["state"] == "input-required":
    waiting = reply["status"]["message"]          # the booker's question and interrupt id
    return input_required(question_in(waiting), resume={"context_id": reply["contextId"],
                          "task_id": reply["id"], "interrupt_id": interrupt_id_in(waiting)})
```

(`input_required` is part 1's helper, with one more field in the request: `resume`. The library's version takes it as `resume=`. `question_in` and `interrupt_id_in` pick those fields out of the status message's data part, the same one part 1's client helper `questions()` reads.)

---

## Step 2: The question climbs

Look at what the planner's wrapper receives: a tool result that is an input request. It doesn't know the question came from another agent. It does exactly what it did in part 1: pauses the planner, whose own task becomes `input-required`.

![Each wrapper pauses its own agent with the same question](diagrams/p2-03-up.png)

The question has climbed a hop. No model was involved: the booker's model called `ask_user` and is waiting; the planner's model called `ask_agent` and is waiting. Neither sees what happens next.

### ⚠️ Trap 1: The MCP server freezes

First real run: the planner calls `ask_agent`, and everything stops. No error. No timeout for five minutes.

The booker was trying to call `ask_user`, **on the same MCP server**. That server was busy: `ask_agent` waited for the booker's reply on the server's event loop, so the whole server sat blocked. The booker waited for the server. The server waited for the booker.

Any wait that blocks the loop does this: a plain `def` tool on mcp 1.x, which runs on the loop, or an `async def` tool that makes a blocking call, on any version. (mcp 2.x runs a plain `def` tool in a worker thread, but an `async def` tool with a blocking call still freezes it.)

![A blocking wait freezes the loop the booker needs; a worker thread frees it](diagrams/p2-06-trap1.png)

**The fix:** make the tool async, and wait in a worker thread, so the server keeps serving. Step 1's code moves into a plain function, `consult`, and the tool runs it in the thread:

```python
def consult(agent, question, resume=None, answer=None):
    reply = send_message(agent, question)         # waits for the peer's reply
    if reply["status"]["state"] == "input-required":
        waiting = reply["status"]["message"]
        return input_required(question_in(waiting), resume={"context_id": reply["contextId"],
                              "task_id": reply["id"], "interrupt_id": interrupt_id_in(waiting)})
    return {"agent": agent, "answer": text_in(reply)}

@server.tool()
async def ask_agent(agent: str, question: str, resume=None, answer=None) -> dict:
    """Ask another agent. resume, answer: leave empty."""
    return await asyncio.to_thread(consult, agent, question, resume, answer)
```

`resume` and `answer` aren't used yet; Step 3 below uses them to deliver answers. "Leave empty" in the docstring is for agents without the wrapper; with it, the model never sees those fields.

---

## Step 3: The answer comes down

The user answers the planner. The planner's wrapper calls `ask_agent` again, now with `answer`, and also with the request's `resume`. That's one change to part 1's wrapper: pass `resume` back when the request has one. In its `while` loop, the line that calls `inner` again becomes:

```python
extra = {"answer": answer}
if "resume" in request:
    extra["resume"] = request["resume"]           # hidden from the model, like answer
result = await call(inner, {**args, **extra})
```

Hide `resume` from the model exactly like `answer` (part 1, trap 3): pop it from the spec, and drop it from `args`.

And `consult`, given `resume` and `answer`, sends the answer to the waiting task instead of starting a new conversation. Its first line becomes:

```python
if resume is not None:
    part = {"kind": "data", "data": {"interruptResponse": {
        "interruptId": resume["interrupt_id"], "response": answer}}}
    reply = send_message(agent, parts=[part], context_id=resume["context_id"], task_id=resume["task_id"])
else:
    reply = send_message(agent, question)
```

The rest of `consult` is unchanged: whatever the peer replies, another question or its final answer, is handled the same way.

The booker's wrapper gets its interrupt answered, calls `ask_user` with the answer, and the booker's model reads "Friday" as if it had asked the user directly.

![The answer retraces the question's path to the one waiting task](diagrams/p2-04-down.png)

When the booker finishes, its task completes, and `ask_agent` returns `{"agent": "booker", "answer": ...}`. The planner's model sees that, and only that, as the result of its one `ask_agent` call.

If the booker asks a second question (the room size), the same thing happens again: `ask_agent` returns another input request, and the planner's wrapper starts its next round, `input:1`.

### ⚠️ Trap 2: Who wrote this resume?

The resume handle decides *which task the answer goes to*. And anything that can call `ask_agent` can hand it one: an agent without the wrapper, a model that guesses the field, another user's conversation with a task id it shouldn't have.

![An unsigned handle sends answers anywhere; a signed one is checked first](diagrams/p2-07-trap2.png)

**The fix:** `ask_agent` records which agent each handle is for, gives it an expiry, and signs it with a `SECRET` only the MCP server knows. In `consult`, on the resume handle (`handle`) just before returning the input request:

```python
handle["agent"] = agent                           # the agent that asked
handle["exp"] = int(time.time()) + 3600
body = json.dumps(handle, sort_keys=True).encode()
handle["sig"] = hmac.new(SECRET, body, hashlib.sha256).hexdigest()
```

On resume, it recomputes the signature and checks it, checks the expiry, and checks the handle is for the agent being called, before anything is sent. Accept a list of secrets (the first signs, all verify), and you can rotate without breaking questions that are still open.

---

## Step 4: Any depth, and who's asking

Nothing above is specific to two agents. Put a supervisor above the planner, and the planner's task in `input-required` is, to the supervisor's `ask_agent`, just another paused peer. Every hop does the same thing, so it works at any depth.

The user should know who's asking, though. So the interrupt's `reason` becomes a dict, as in the library (part 1, step 3): the question, its options, and `asked_by`. Each wrapper the question passes adds its own agent's name to `asked_by`:

```python
reason = {
    "question": request["question"],
    "options": request.get("options") or [],
    "asked_by": [*(request.get("asked_by") or []), agent.name],
}
```

In the wrapper's loop, build this just before `interrupt()`, and pass `reason=reason` instead of `reason=request["question"]`. `agent` is the running agent, from `invocation_state`.

And `consult` must pass the peer's `asked_by` on, or the booker's name is lost at the first hop. Its `input-required` branch becomes:

```python
if reply["status"]["state"] == "input-required":
    waiting = reply["status"]["message"]
    reason = reason_in(waiting)                   # the peer's interrupt reason
    return input_required(reason["question"], reason["options"], asked_by=reason["asked_by"],
                          resume={"context_id": reply["contextId"], "task_id": reply["id"],
                                  "interrupt_id": interrupt_id_in(waiting)})
```

`reason_in` picks the interrupt's `reason` out of the status message's data part, like `question_in`. `input_required` puts `asked_by` in the request, next to `resume`; the library's version takes both.

![asked_by grows by one name at every hop](diagrams/p2-05-path.png)

The asking agent is always first. The last one is the agent talking to the user, so the question text leaves it out: `booker asks: Which date?` with one hop, `booker (via planner) asks: Which date?` with two.

**`consult`, put together.** Here it is whole, with its helpers: the A2A call, the handle signing from trap 2 and its checks on resume. Behind trap 1's async `ask_agent`, it carries a booker's two questions through a planner to the user and back:

```python
import hashlib, hmac, json, time, urllib.request, uuid

from strands_a2a_hitl.contract import input_required

PEERS = {"booker": "http://booker:9000/"}         # agent name -> A2A URL
SECRET = b"change-me"                             # from your secret store; the same on every replica


def send_message(agent, text=None, parts=None, context_id=None, task_id=None):
    message = {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()),
               "parts": parts or [{"kind": "text", "text": text}]}
    if context_id:                                # answering a task that waits
        message |= {"contextId": context_id, "taskId": task_id}
    body = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send", "params": {"message": message}}
    request = urllib.request.Request(PEERS[agent], json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=300) as response:
        reply = json.load(response)
    if "error" in reply:
        raise RuntimeError(f"{agent} returned an error: {reply['error']}")
    return reply["result"]                        # the A2A task


def text_in(task):
    return "".join(p.get("text", "") for a in task.get("artifacts", []) for p in a["parts"] if p["kind"] == "text")


def first_interrupt(message):                     # the first open question in a status message
    return next(i for p in message["parts"] if p["kind"] == "data" for i in p["data"].get("interrupts", []))


def sign(handle):
    return hmac.new(SECRET, json.dumps(handle, sort_keys=True).encode(), hashlib.sha256).hexdigest()


def consult(agent, question, resume=None, answer=None):
    if resume is not None:                        # step 3: deliver the answer, after trap 2's checks
        handle = {k: v for k, v in resume.items() if k != "sig"}
        if not hmac.compare_digest(sign(handle), str(resume.get("sig"))) or handle["agent"] != agent:
            raise ValueError("This answer's resume handle was not issued here; ask the question again.")
        if handle["exp"] < time.time():
            raise ValueError(f"The question from {agent} expired; ask the user to start again.")
        part = {"kind": "data", "data": {"interruptResponse": {
            "interruptId": handle["interrupt_id"], "response": answer}}}
        reply = send_message(agent, parts=[part], context_id=handle["context_id"], task_id=handle["task_id"])
    else:
        reply = send_message(agent, question)

    if reply["status"]["state"] == "input-required":   # step 1: a paused peer is an input request
        waiting = first_interrupt(reply["status"]["message"])
        reason = waiting["reason"]
        handle = {"agent": agent, "context_id": reply["contextId"], "task_id": reply["id"],
                  "interrupt_id": waiting["interruptId"], "exp": int(time.time()) + 3600}
        return input_required(reason["question"], reason.get("options"), asked_by=reason.get("asked_by"),
                              resume={**handle, "sig": sign(handle)})
    return {"agent": agent, "answer": text_in(reply)}
```

`first_interrupt` is where the earlier `question_in`, `reason_in` and `interrupt_id_in` come from: its `reason` holds the question, and it has the `interruptId`. An error raised here reaches the planner's model as a failed tool call, so write it for the model to pass on. Left out, and in the library: several secrets for rotation, failed peer tasks, metadata, and sessions on AgentCore.

---

## The edges

**Several open questions.** A peer can have more than one question open at once, for example when its model called two tools in parallel and both asked. `ask_agent` passes on the first. Strands asks the others again after that answer, so they reach the user one by one.

![Of several open questions, one is passed on at a time](diagrams/p2-08-several.png)

**Questions that expire.** The handle's expiry is one clock. The peer's process is another: if the booker's session ended while the user was away, the answer has nowhere to go. Either way, `ask_agent` raises an error whose message a model can relay, for example *"The question from booker expired; ask the user to start again."* The planner's model sees it as a failed tool call, and tells the user.

**Context that should follow the question.** Some things belong to the whole conversation, like a hop counter to stop agents consulting each other forever. Put them in the A2A message's metadata, and keep them in the handle, so a resume sends the same metadata without the caller remembering it.

---

## Where does the paused agent live?

In memory. A paused Strands agent is a Python object waiting in a process. **The answer has to reach that process.**

![The answer must reach the process holding the paused agent](diagrams/p2-09-sticky.png)

- On **Amazon Bedrock AgentCore Runtime**, each session runs in its own microVM, and calls with the same `runtimeSessionId` reach it. So `ask_agent` picks a session id for each new conversation, keeps it in the handle, and sends every resume with it.
- On **ECS or Kubernetes** with several replicas of an agent, route by A2A `contextId` (sticky sessions), or store agent state outside the process (a Strands session manager and a persistent A2A task store).
- The **MCP server** keeps nothing between a consult and its resume: the signed handle carries it all. Run as many replicas as you like, with the same secret.

---

## All of it, packaged

Steps 1 to 4, both traps and the edges are **`PeerConsultant`** in [strands-a2a-hitl](https://github.com/mlops-pltf/strands-a2a-hitl). Its `consult(agent, question, resume=..., answer=...)` is the body of your `ask_agent`. How it reaches agents is a **transport**: `HttpTransport` for plain A2A over HTTP, `AgentCoreTransport` for AgentCore Runtime.

![PeerConsultant inside ask_agent, with a transport to the peers](diagrams/p2-10-library.png)

The MCP server from part 1 gets one more tool:

```python
from strands_a2a_hitl.mcp import HttpTransport, PeerConsultant

consultant = PeerConsultant(HttpTransport({"booker": "http://booker:9000/"}))  # secret: STRANDS_A2A_HITL_SECRET

@server.tool()
async def ask_agent(agent: str, question: str, resume: dict | None = None, answer=None) -> dict:
    """Ask another agent. resume, answer: leave empty."""
    return await consultant.consult(agent, question, resume=resume, answer=answer)
```

On AgentCore, swap the transport, mapping each agent's name to its runtime ARN:

```python
from strands_a2a_hitl.agentcore import AgentCoreTransport

consultant = PeerConsultant(AgentCoreTransport({"booker": BOOKER_RUNTIME_ARN}))
```

The planner itself needs nothing new: it's an agent like the booker, with `pausable` tools, served by `PausableA2AServer`, as in part 1. The `PausableTool` you already have passes `resume` back and adds to `asked_by`.

What I'd keep, even if you never use the library:

- **A paused peer is an input request.** Not a failure, and not something a model should handle.
- **No model sees the pause.** The question climbs and the answer comes down in plain code, so it works at any depth.
- **Never block the server that the peer will call back.** Consult in a worker thread.
- **Sign what travels.** A resume handle decides where an answer goes.
- **The answer must reach the process that paused.** Know where your paused agents live.

The code, docs and tests are on GitHub: [strands-a2a-hitl](https://github.com/mlops-pltf/strands-a2a-hitl).

---

## A note on how this was built

I worked through this with Claude. It helped me learn the parts of Strands and A2A I hadn't touched before (how interrupts resume, what the executor does with artifacts), drafted much of the code, and kept asking "what happens if…?". I chose the design, ran it against real agents, and kept only what the tests proved. The traps in this post are the ones we actually hit.
