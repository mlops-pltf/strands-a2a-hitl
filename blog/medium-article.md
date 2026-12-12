# Your Agent Is Three Hops Deep. It Needs to Ask the User Something.

## Human-in-the-loop for chains of Strands agents over A2A, and the six traps between "pause" and "carry on"

You've built a small team of agents. The user talks to a **planner**. The planner hands room bookings to a **booker**, another agent, reached over A2A through an MCP tool.

The user types: *"Book a meeting room."*

The booker has a problem. Which day? How big a room? The user knows. The booker can't ask. It's two hops away from the user, and the only voice it has is its final answer.

So it does what agents do when they can't ask: it guesses. *"Booked a medium room for tomorrow."*

Let's fix that, one step at a time. Each step works. Most of them then break in a way you'll want to have seen coming. At the end, every piece we build has a name in a small library, [strands-a2a-hitl](https://github.com/mlops-pltf/strands-a2a-hitl), so you can use it instead of rebuilding it.

## Step 1: One agent, one question

Strands has this built in. A tool can **interrupt** its agent: the agent stops, and when it's resumed with a response, the same call returns the answer.

```python
from strands import Agent, ToolContext, tool

@tool(context=True)
def book_room(size: str, tool_context: ToolContext) -> str:
    date = tool_context.interrupt("date", reason="Which date?")
    return f"Booked a {size} room for {date}."
```

Serve the agent over A2A, and the interrupt becomes an A2A task in state `input-required`:

```python
from strands.multiagent.a2a import A2AServer

A2AServer(agent=Agent(name="booker", tools=[book_room])).serve()
```

The task's status message carries the question and the interrupt's id. The client answers with a message on the same task whose only part is an `interruptResponse` (that id and the answer), and the agent carries on.

For one agent with local tools, you're done. But our booker's tools aren't local.

## Step 2: The tool lives on an MCP server

Ours sit on an MCP server, where one policy decides which agent may call what. And an MCP server can't stop its caller's event loop. All it can do is return a result.

So let the result *say* it needs input:

```python
def ask_user(question: str, options: list[str] | None = None, answer=None) -> dict:
    if answer is None:
        return {"type": "strands-a2a-hitl.input/v1", "status": "input_required",
                "question": question, "options": options or []}
    return {"type": "strands-a2a-hitl.input/v1", "status": "answered", "answer": answer}
```

Plain JSON, so any MCP server in any language can return it. Call this shape an **input request**; `input_required(question, options)` is a one-line helper that builds it.

Now the agent has to turn that result into a pause. A Strands tool is an object with an async `stream()` method that yields events, the last one being the result. So we write a tool that wraps another tool, and in its `stream()`:

```python
result = await call(inner, args)                  # run the wrapped tool, keep its result
if request := input_request(result):              # is the result an input request?
    answer = tool_context.interrupt("input", reason=request["question"])
    result = await call(inner, {**args, "answer": answer})
yield ToolResultEvent(result)
```

`ToolResultEvent` is the Strands event that carries a tool's result. `input_request()` looks for our JSON in the tool result (MCP tools return it as structured content or as text). Wrap each of the agent's tools this way, and any of them can pause it. The MCP server asks, the agent pauses, the user answers.

In [the library](https://github.com/mlops-pltf/strands-a2a-hitl), this wrapper is **`PausableTool`**, and **`pausable([...])`** wraps a whole list of tools, including an `MCPClient` and every tool it loads. Try it.

## Trap 1: The tool runs again

It works, but the logs are odd. Each tool call that asked was made twice.

When Strands resumes an interrupted tool, it doesn't jump back into the middle of it. **It runs the tool's `stream()` again from the top.** So our wrapper calls the MCP tool again, gets a fresh input request, and only then reaches `interrupt()`, which now returns the answer.

For `ask_user` that's a wasted call. For a tool that talks to another agent (we'll get there), it's a second conversation with that agent, while the first one waits forever for its answer.

The fix is to remember. Before pausing, save the result in the agent's state, keyed by the tool-use id. When `stream()` runs again, start from it:

```python
paused = agent.state.get("paused") or {}
if use_id in paused:                              # resuming: the call was already made
    result = paused.pop(use_id)
else:
    result = await call(inner, args)
# ...and just before pausing: paused[use_id] = result; agent.state.set("paused", paused)
```

## Trap 2: The second question answers itself

The booker needs two things: the date, then the room size. So the wrapper's `if` becomes a `while`: the tool may ask again after it gets an answer.

The user answers "Friday", the booker asks for the room size, and, without waiting for the user, gets "Friday" again.

Strands derives an interrupt's id from the tool-use id and the interrupt's *name*. Same tool call, same name, same id: Strands thinks the second question was already answered. Give each round its own name:

```python
round_ = 0
while request := input_request(result):
    answer = tool_context.interrupt(f"input:{round_}", reason=request["question"])
    result = await call(inner, {**args, "answer": answer})
    round_ += 1
```

(The round number is saved in the agent's state with the result, so a resume continues the count.)

## Trap 3: The model answers its own question

Look at `ask_user`'s signature again. `answer` is a parameter, so it's in the tool's schema, and the model can see it.

Sooner or later a model "helps" by calling `ask_user(question="Which date?", answer="tomorrow")`. The user never sees the question.

`answer` (and `resume`, coming up) are fields only the wrapper may set. Remove them from the schema the wrapper shows the model, and from whatever the model sends:

```python
for field in ("answer", "resume"):
    spec["inputSchema"]["json"]["properties"].pop(field, None)

args = {k: v for k, v in tool_use["input"].items() if k not in ("answer", "resume")}
```

Now only the user answers.

## Step 3: Going up a hop

That's one agent pausing. But the user talks to the planner, and the planner reaches the booker through an MCP tool, `ask_agent(agent, question)`, which sends the booker an A2A message and returns its answer.

When the booker pauses, its reply is a task in `input-required`. Normally that's a failure: "the agent didn't answer". Here's the trick: **it's just another input request.** `ask_agent` returns the booker's question as its own, with a `resume` handle saying which task is waiting:

```python
reply = send_message(peer, question)              # A2A message/send; returns the task
if reply["status"]["state"] == "input-required":
    waiting = reply["status"]["message"]          # the booker's question and interrupt id
    return input_required(question_in(waiting), resume={"context_id": reply["contextId"],
                          "task_id": reply["id"], "interrupt_id": interrupt_id_in(waiting)})
return {"agent": peer, "answer": text_in(reply)}
```

(`question_in` and the other `_in` helpers just pick those fields out of the A2A JSON.) The planner's wrapper sees an input request, the same as in step 2, and pauses the planner. The question has climbed a hop, and no model was involved.

The answer comes down the same path. The planner's wrapper calls `ask_agent` again, adding `resume` and `answer` (that's why the wrapper passes `resume` back when a request has one). `ask_agent` sends the answer as an `interruptResponse` to the booker's waiting task. The booker's wrapper gets it, calls `ask_user` with the answer, and the booker's model carries on.

Every hop does the same thing, so it works at any depth. Each wrapper also adds its agent's name to the question's path, `asked_by: ["booker", "planner"]`, so the UI can say who is asking.

In [the library](https://github.com/mlops-pltf/strands-a2a-hitl), this consult-and-resume logic is **`PeerConsultant`**: its `consult(agent, question, resume=..., answer=...)` is the body of your `ask_agent` tool.

## Trap 4: The MCP server freezes

First real run: the planner calls `ask_agent`, and everything stops. No error. No timeout for five minutes.

The booker was trying to call `ask_user`, **on the same MCP server**. That server was busy: `ask_agent` was a plain `def`, and a sync tool runs on the server's event loop, so the whole server sat blocked waiting for the booker's reply. The booker waited for the server. The server waited for the booker.

Make the tool async, and wait in a worker thread, so the server keeps serving:

```python
@server.tool()
async def ask_agent(agent: str, question: str, resume=None, answer=None) -> dict:
    """Ask another agent. resume, answer: leave empty."""
    return await asyncio.to_thread(consult, agent, question, resume, answer)
```

Here `consult` is the step 3 code; `PeerConsultant.consult()` already runs in a worker thread.

## Trap 5: Who wrote this resume?

The `resume` handle travels up through other agents and comes back with the answer. It decides *which task the answer is sent to*. And anything that can call `ask_agent` can hand it a handle.

So `ask_agent` signs the handles it issues, and gives them an expiry:

```python
handle["exp"] = int(time.time()) + 3600
body = json.dumps(handle, sort_keys=True).encode()
handle["sig"] = hmac.new(secret, body, hashlib.sha256).hexdigest()
```

On resume, it checks the signature, the expiry, and that the handle is for the agent being called, before anything is sent. Accept a list of secrets (the first signs, all verify), and you can rotate without breaking questions that are still open. `PeerConsultant` takes its secret as an argument or from `STRANDS_A2A_HITL_SECRET`.

## Trap 6: "Let me check the date.Booked a large room for Friday."

The happy path works. But the final answer reads:

> *Let me check the date.Booked a large room for Friday.*

A task that pauses runs in several turns. The text the model wrote *before* it asked went into the task's output, and the next turn added to it.

This one is on the serving side. `A2AServer` runs the agent through Strands' `StrandsA2AExecutor`, and the executor writes the model's text into the task's artifact. Subclass it, give that artifact a fixed id, and each turn replaces it, so the finished task holds only the last turn's answer:

```python
class PausableA2AExecutor(StrandsA2AExecutor):
    async def _stream_agent(self, agent, prompt, invocation_state, updater, stream_state):
        if stream_state is not None:
            stream_state.artifact_id = f"{updater.task_id}-response"
        await super()._stream_agent(agent, prompt, invocation_state, updater, stream_state)
```

While we're in there, the same class overrides `_handle_interrupt_result` so a pause reads well: a text part like `booker asks: Which date?`, built from `asked_by`, next to the data part with the interrupts. (The last agent in the path is the one talking to the user, so it's left out; one hop deeper, it reads `booker (via planner) asks: ...`.) `A2AServer` creates its executor itself, so **`PausableA2AServer`** is an `A2AServer` that swaps in this one.

## The last question: where does the paused agent live?

In memory. A paused Strands agent is a Python object waiting in a process. **The answer has to reach that process.**

- On **Amazon Bedrock AgentCore Runtime**, each session gets its own microVM, and calls with the same `runtimeSessionId` reach it. So a consult picks a session id once, keeps it in the handle, and its resumes reuse it. That's **`AgentCoreTransport`**.
- On **ECS or Kubernetes** with several replicas, route by A2A `contextId` (sticky sessions), or store agent state outside the process.
- The **MCP server** keeps nothing between a consult and its resume: the signed handle carries it all.

## The user's side

The UI talks A2A to the planner. Two helpers do the work: `questions(response)` reads the open questions out of an `input-required` task (interrupt id, text, options, `asked_by`), and `answer_message(q, answer)` builds the reply:

```python
{"kind": "message", "role": "user", "messageId": "<new uuid>",
 "contextId": q.context_id, "taskId": q.task_id,
 "parts": [{"kind": "data", "data": {"interruptResponse": {
     "interruptId": q.interrupt_id, "response": "Friday"}}}]}
```

With `send()` posting a JSON-RPC `message/send` to the planner, the whole UI is a loop:

```python
def user_message(text):
    return {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()),
            "parts": [{"kind": "text", "text": text}]}

response = send(user_message("Book a room"))
while open_questions := questions(response):
    q = open_questions[0]                         # one at a time; the agent asks the rest again
    response = send(answer_message(q, input(f"{q.asked_by[0]} asks: {q.text} ")))
```

A paused task accepts only answers, so give the user a **Skip** button: `answer_message(q, skip=True)` answers `{"declined": true}`, and `ask_user` tells the model to carry on without the information.

## All of it, packaged

Everything above is in a small library, **[strands-a2a-hitl](https://github.com/mlops-pltf/strands-a2a-hitl)**, under the names we met on the way. Here is the booker and planner setup with it.

The MCP server, with `ask_user` and an `ask_agent` built on `PeerConsultant`:

```python
server = MCPServer("tools")
add_ask_user(server)
consultant = PeerConsultant(HttpTransport({"booker": "http://booker:9000/"}))  # secret: STRANDS_A2A_HITL_SECRET

@server.tool()
async def ask_agent(agent: str, question: str, resume: dict | None = None, answer=None) -> dict:
    """Ask another agent. resume, answer: leave empty."""
    return await consultant.consult(agent, question, resume=resume, answer=answer)

server.run(transport="streamable-http", port=8000)
```

Each agent, with `pausable` tools, served by `PausableA2AServer` (one agent per A2A conversation, so each has its own paused state):

```python
def make_agent(context_id):
    return Agent(name="booker", tools=pausable([MCPClient(url="http://tools:8000/mcp")]))

PausableA2AServer(agent_factory=make_agent, enable_a2a_compliant_streaming=True).serve()
```

The imports:

```python
from mcp.server import MCPServer
from strands import Agent
from strands.tools.mcp import MCPClient
from strands_a2a_hitl.agent import PausableA2AServer, pausable
from strands_a2a_hitl.mcp import HttpTransport, PeerConsultant, add_ask_user
from strands_a2a_hitl.client import answer_message, questions
```

`pip install "strands-a2a-hitl[strands,mcp]"`. It works with any Strands agent and adds no agent class. Each of the six traps is handled, and has a test.

What I'd keep, even if you never use the library:

- **Let tools request input; let the agent pause.** One JSON shape and one wrapper, instead of special cases per tool.
- **A tool that asks is called twice.** No side effects before it has the answer.
- **Only the user answers.** Hide the answer fields from the model.
- **No model sees the pause.** The question climbs and the answer comes down in plain code, so it works at any depth.

The code and docs are on GitHub: [strands-a2a-hitl](https://github.com/mlops-pltf/strands-a2a-hitl).
