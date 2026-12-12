# Your Agent Is Three Hops Deep. It Needs to Ask the User Something.

## Human-in-the-loop for chains of Strands agents over A2A, and the six traps between "pause" and "carry on"

You've built a small team of agents. The user talks to a **planner**. The planner hands room bookings to a **booker**, another agent, reached over A2A through an MCP tool.

The user types: *"Book a meeting room."*

The booker has a problem. Which day? How big a room? The user knows. The booker can't ask. It's two hops away from the user, and the only voice it has is its final answer.

So it does what agents do when they can't ask: it guesses. *"Booked a medium room for tomorrow."*

Let's fix that, one step at a time. Each step works. Most of them then break in a way you'll want to have seen coming.

## Step 1: One agent, one question

Strands has this built in. A tool can **interrupt** its agent: the agent stops, and when you resume it with a response, the same call returns the answer.

```python
@tool(context=True)
def book_room(size: str, tool_context: ToolContext) -> str:
    """Book a meeting room."""
    date = tool_context.interrupt("date", reason="Which date?")
    return f"Booked a {size} room for {date}."
```

Serve that agent over A2A and the interrupt becomes the A2A task state `input-required`, with the question in the status message. Your UI answers with an `interruptResponse` on the same task, and the agent carries on.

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

Plain JSON. Any MCP server, in any language, can return it.

Then, inside the agent, wrap each tool. When a result is an input request, the wrapper interrupts the agent. When the answer arrives, it calls the tool again with `answer` filled in:

```python
result = await call(tool, args)
if (request := input_request(result)):
    answer = ctx.interrupt("input", reason=request["question"])
    result = await call(tool, {**args, "answer": answer})
yield result
```

Six lines. The MCP server asks, the agent pauses, the user answers. Try it.

## Trap 1: The tool runs again

It works, but the logs are odd. Each tool call that asked was made twice.

When Strands resumes an interrupted tool, it doesn't jump back into the middle of it. **It runs the tool again from the top.** So our wrapper makes the MCP call again, gets a fresh `input_required`, and only then reaches `interrupt()`, which now returns the answer.

For `ask_user` that's a wasted call. For a tool that talks to another agent (we'll get there), it's a second conversation with that agent, while the first one waits forever for its answer.

The fix is to remember. Keep the last result in the agent's state, keyed by the tool-use id, and skip calls already made:

```python
paused = agent.state.get("paused") or {}
if use_id in paused:
    result = paused[use_id]            # resuming: the call was made
else:
    result = await call(tool, args)
```

## Trap 2: The second question answers itself

The booker needs two things: the date, then the room size. The user answers "Friday", and the booker asks the second question. Then, without waiting for the user, it gets "Friday" again.

Strands derives an interrupt's id from the tool-use id and the interrupt's *name*. Same tool call, same name, same id: Strands thinks the question was already answered.

Give each round its own name:

```python
answer = ctx.interrupt(f"input:{round_}", reason=request["question"])
...
round_ += 1
```

## Trap 3: The model answers its own question

Look at `ask_user`'s signature again. `answer` is a parameter, so it's in the tool's schema, and the model can see it.

Sooner or later a model "helps" by calling `ask_user(question="Which date?", answer="tomorrow")`. The user never sees the question.

`answer` (and `resume`, coming up) are fields only the wrapper may set. Remove them from the schema the model sees, and from whatever the model sends:

```python
for field in ("answer", "resume"):
    schema["properties"].pop(field, None)

args = {k: v for k, v in tool_use["input"].items() if k not in ("answer", "resume")}
```

Now only the user answers.

## Step 3: Going up a hop

That's one agent pausing. But the user talks to the planner, and the booker is reached through an MCP tool, `ask_agent`, that sends it an A2A message.

When the booker pauses, `ask_agent` gets back a task in `input-required`. Normally that's a failure: "the agent didn't answer". Here's the trick: **it's just another input request.** `ask_agent` returns the booker's question as its own:

```python
reply = send_a2a(peer, question)
if reply["status"]["state"] == "input-required":
    return input_required(booker_question, resume={
        "context_id": ..., "task_id": ..., "interrupt_id": ...})
return {"agent": peer, "answer": text_of(reply)}
```

The planner's wrapper sees an input request, the same as before, and pauses the planner. The question has climbed a hop, and no model was involved.

The answer goes down the same path. The planner's wrapper calls `ask_agent` again with `resume` and `answer`. `ask_agent` sends an `interruptResponse` to the booker's waiting task. The booker's wrapper gets it, calls `ask_user` with the answer, and the booker's model carries on.

Every hop does the same thing, so it works for any depth. Each wrapper adds its agent's name to the question's path (`asked_by: ["booker", "planner"]`), so the UI can say who is asking:

```text
booker (via planner) asks: Which date?
```

## Trap 4: The MCP server freezes

First real run: the planner calls `ask_agent`, and everything stops. No error. No timeout for five minutes.

The booker was trying to call `ask_user`, **on the same MCP server**. That server was busy: our tool was a plain `def`, and a sync tool runs on the server's event loop, so the loop sat blocked waiting for the booker to reply. The booker waited for the server. The server waited for the booker.

Wait in a worker thread, so the server keeps serving:

```python
@server.tool()
async def ask_agent(agent: str, question: str, resume=None, answer=None) -> dict:
    return await asyncio.to_thread(consult, agent, question, resume, answer)
```

## Trap 5: Who wrote this resume?

The `resume` handle travels up through other agents and comes back with the answer. It says *which task to send this answer to*. Anything that can call `ask_agent` can hand it a handle.

So sign it, and give it an expiry:

```python
body = json.dumps(handle, sort_keys=True).encode()
handle["sig"] = hmac.new(secret, body, hashlib.sha256).hexdigest()
```

On resume, check the signature and expiry, and check the handle is for the agent being called, before anything is sent. If you accept a list of secrets (the first signs, all verify), you can rotate without breaking questions that are still open.

## Trap 6: "Let me check the date. Booked for Friday."

The happy path works. The final answer reads:

> *Let me check the date.Booked a large room for Friday.*

A task that pauses runs in several turns. The text the model wrote *before* it asked ("Let me check the date.") went into the task's output, and each turn added to it.

Give the task's text artifact a fixed id and replace it each turn, so the finished task holds only the last turn's answer. With Strands' A2A executor, that means one override:

```python
async def _stream_agent(self, agent, prompt, state, updater, stream_state):
    if stream_state is not None:
        stream_state.artifact_id = f"{updater.task_id}-response"
    await super()._stream_agent(agent, prompt, state, updater, stream_state)
```

## The last question: where does the paused agent live?

In memory. A paused Strands agent is a Python object waiting in a process. **The answer has to reach that process.**

- On **Amazon Bedrock AgentCore Runtime**, each session gets its own microVM, and calls with the same `runtimeSessionId` reach it. So a consult picks a session id once, and its resumes reuse it.
- On **ECS or Kubernetes** with several replicas, route by A2A `contextId` (sticky sessions), or store agent state outside the process.
- The **MCP server** keeps nothing: the signed handle carries everything a resume needs.

## The user's side

From the UI, it's a loop: send, and while there are open questions, answer one.

```python
response = send(user_message("Book a meeting room"))
while open_questions := questions(response):
    q = open_questions[0]
    response = send(answer_message(q, input(f"{q.asked_by[0]} asks: {q.text} ")))
```

A paused task accepts only answers, so give the user a **Skip** button. Skip answers with `{"declined": true}`, and `ask_user` tells the model to carry on without the information.

## All of it, packaged

I've put all of this into a small library, **strands-a2a-hitl**. In your code it comes down to a few lines:

```python
add_ask_user(server)                                          # an MCP server

Agent(name="booker", tools=pausable([MCPClient(url=MCP_URL)]))  # an agent
PausableA2AServer(agent_factory=make_agent).serve()             # how it's served

consultant = PeerConsultant(HttpTransport({"booker": BOOKER_URL}))  # agents that consult agents
```

`pip install "strands-a2a-hitl[strands]"`. It works with any Strands agent, adds no agent class, and handles all six traps above. `AgentCoreTransport` covers AgentCore Runtime.

What I'd keep, even if you never use the library:

- **Let tools request input; let the agent pause.** One JSON shape and one wrapper, instead of special cases per tool.
- **A tool that asks is called twice.** No side effects before it has the answer.
- **Only the user answers.** Hide the answer fields from the model.
- **No model sees the pause.** The question climbs and the answer descends in plain code, so it works at any depth.

The code and docs are on GitHub: [strands-a2a-hitl](https://github.com/mlops-pltf/strands-a2a-hitl).
