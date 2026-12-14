# Human-in-the-Loop for Strands Agents: Pausing on an MCP Tool

### One agent asks its user over A2A, and four traps between "pause" and "carry on"

You've built an agent. It books meeting rooms. It's a Strands agent served over A2A, and its tools live on an MCP server.

The user types: *"Book a meeting room."*

The booker has a problem. Which day? How big a room? The user knows. The booker can't ask: its only voice is its final answer.

![The booker needs to ask the user, but has no way to](diagrams/p1-01-setup.png)

So it does what agents do when they can't ask: it guesses. *"Booked a medium room for tomorrow."*

Let's fix that, one step at a time. Each step works. Most of them then break in a way you'll want to have seen coming. At the end, every piece we build has a name in a small library, [strands-a2a-hitl](https://github.com/mlops-pltf/strands-a2a-hitl), so you can use it instead of rebuilding it.

This is part 1: one agent asking its user. [Part 2](https://medium.com/@saumalya75/human-in-the-loop-across-a-chain-of-strands-a2a-agents-c5234b521fb1) takes the question through a chain of agents.

---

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

![A Strands interrupt, served over A2A](diagrams/p1-02-interrupt.png)

The task's status message carries the question and the interrupt's id. The client answers with a message on the same task whose only part is an `interruptResponse` (that id and the answer), and the agent carries on.

Notice the "runs again" arrow: on resume, the tool *runs again*, and this time `interrupt("date")` returns the answer. Keep that in mind.

For one agent with local tools, you're done. But our booker's tools aren't local.

---

## Step 2: The tool lives on an MCP server

Ours sit on an MCP server, where one policy decides which agent may call what. And an MCP server can't pause the agent that called it. All it can do is return a result.

So let the result *say* it needs input:

```python
def input_required(question, options=None):
    return {"type": "strands-a2a-hitl.input/v1", "status": "input_required",
            "question": question, "options": options or []}

def ask_user(question: str, options: list[str] | None = None, answer=None) -> dict:
    if answer is None:
        return input_required(question, options)
    return {"type": "strands-a2a-hitl.input/v1", "status": "answered", "answer": answer}
```

Plain JSON, so any MCP server in any language can return it. Call this shape an **input request**, and `input_required()` the helper that builds one. In [the library](https://github.com/mlops-pltf/strands-a2a-hitl) it's `strands_a2a_hitl.contract.input_required`.

Now the agent has to turn that result into a pause. A Strands tool is an object with an async `stream()` method that yields events, the last one being the result. So we write a tool that wraps another tool:

```python
class PausableTool(AgentTool):
    def __init__(self, inner):
        super().__init__()
        self.inner = inner                        # the wrapped tool, e.g. one MCP tool

    async def stream(self, tool_use, invocation_state, **kwargs):
        inner, args = self.inner, tool_use["input"]
        agent = invocation_state["agent"]
        tool_context = ToolContext(tool_use=tool_use, agent=agent, invocation_state=invocation_state)

        async def call(tool, args):               # run a tool, keep its result
            result = None
            async for event in tool.stream({**tool_use, "input": args}, invocation_state):
                if isinstance(event, ToolResultEvent):
                    result = event["tool_result"]
            return result

        ...                                       # the pause, below
```

What each piece is:

- Strands calls `stream()` with `tool_use`, the model's call, and `invocation_state`, which holds the running agent.
- A `@tool` function gets its `tool_context` from Strands; a wrapper builds its own.
- `call` lives inside `stream()`, so it can use `tool_use` and `invocation_state`. It sends `inner` the model's call with the input swapped for `args`, so a second call can add `answer`. `inner.stream()` yields several events, and `call` keeps only the `ToolResultEvent`, the one that carries the tool's result.
- The class also passes `inner`'s name and spec through, so the model sees the same tool. The full class is at the end of this step.

Now the pause itself. This code replaces the `...`:

```python
result = await call(inner, args)                  # run the wrapped tool, keep its result
if request := input_request(result):              # is the result an input request?
    try:
        answer = tool_context.interrupt("input", reason=request["question"])
    except InterruptException as e:               # no answer yet: pause the agent
        yield ToolInterruptEvent(tool_use, [e.interrupt])
        return
    result = await call(inner, {**args, "answer": answer})
yield ToolResultEvent(result)
```

With no answer yet, `interrupt()` raises `InterruptException`. A `@tool` function leaves that to Strands; a wrapper catches it and yields `ToolInterruptEvent`, the event that stops the agent. Once the user answers, `interrupt()` returns the answer instead.

`input_request()` looks for our JSON in the tool result (MCP tools return it as structured content or as text); the library has it next to `input_required`, in `strands_a2a_hitl.contract`. Here is the whole round trip:

![The wrapper turns an input request into a pause, and the answer into a second call](diagrams/p1-03-wrapper.png)

Wrap each of the agent's tools this way, and any of them can pause it. The MCP server asks, the agent pauses, the user answers.

In [the library](https://github.com/mlops-pltf/strands-a2a-hitl), this wrapper is **`PausableTool`**, and **`pausable([...])`** wraps a whole list of tools, including an `MCPClient` and every tool it loads. Try it.

### ⚠️ Trap 1: The tool runs again

It works, but the logs are odd. Each tool call that asked was made twice.

Remember step 1: when Strands resumes an interrupted tool, it doesn't jump back into the middle of it. **It runs the tool's `stream()` again from the top.** So our wrapper calls the MCP tool again, gets a fresh input request, and only then reaches `interrupt()`, which now returns the answer.

![Without the fix, the resume repeats the call; with it, the saved result is used](diagrams/p1-04-trap1.png)

For `ask_user` that's a wasted call. For a tool that talks to another agent (part 2), it's a second conversation with that agent, while the first one waits forever for its answer.

**The fix:** remember. Before pausing, save the result in the agent's state, keyed by the tool-use id. When `stream()` runs again, start from it. This replaces the pause code's first line, `result = await call(inner, args)`:

```python
use_id = tool_use["toolUseId"]
paused = agent.state.get("paused") or {}
if use_id in paused:                              # resuming: the call was already made
    result = paused[use_id]
else:
    result = await call(inner, args)
```

And in the `except`, before the `yield`, save it:

```python
paused[use_id] = result
agent.state.set("paused", paused)
```

Once the tool has its final result, drop the entry: `paused.pop(use_id, None)`, and set the state again.

### ⚠️ Trap 2: The second question answers itself

The booker needs two things: the date, then the room size. So the wrapper's `if` becomes a `while`: the tool may ask again after it gets an answer.

The user answers "Friday", the booker asks for the room size, and, without waiting for the user, gets "Friday" again.

Strands derives an interrupt's id from the tool-use id and the interrupt's *name*. Same tool call, same name, same id: Strands thinks the second question was already answered.

![Reusing the interrupt name returns the previous answer](diagrams/p1-05-trap2.png)

**The fix:** give each round its own name, in the `while` loop:

```python
while request := input_request(result):
    try:
        answer = tool_context.interrupt(f"input:{round_}", reason=request["question"])
    except InterruptException as e:
        ...                                       # save result and round_, then pause, as before
    result = await call(inner, {**args, "answer": answer})
    round_ += 1
```

`round_` starts at 0 on the first run. Save it in the agent's state next to the result, so a resume continues the count instead of starting at `input:0` again.

### ⚠️ Trap 3: The model answers its own question

Look at `ask_user`'s signature again. `answer` is a parameter, so it's in the tool's schema, and the model can see it.

Sooner or later a model "helps" by calling `ask_user(question="Which date?", answer="tomorrow")`. The user never sees the question.

![The wrapper removes answer, so the user is asked](diagrams/p1-06-trap3.png)

**The fix:** `answer` is a field only the wrapper may set. Remove it from the schema the wrapper shows the model (`spec`, the wrapped tool's spec), and from whatever the model sends (`tool_use`):

```python
spec["inputSchema"]["json"]["properties"].pop("answer", None)

args = {k: v for k, v in tool_use["input"].items() if k != "answer"}
```

The first line goes in `__init__`, on a copy of `inner.tool_spec` that the wrapper's `tool_spec` returns. The second replaces `args = tool_use["input"]` in `stream()`. Now only the user answers.

**The wrapper, put together.** With all three fixes, here is the whole class. It runs as is with the Strands versions below:

```python
import copy

from strands.interrupt import InterruptException
from strands.types._events import ToolInterruptEvent, ToolResultEvent
from strands.types.tools import AgentTool, ToolContext
from strands_a2a_hitl.contract import input_request


class PausableTool(AgentTool):
    def __init__(self, inner):
        super().__init__()
        self.inner = inner
        self._spec = copy.deepcopy(inner.tool_spec)
        self._spec["inputSchema"]["json"]["properties"].pop("answer", None)   # trap 3

    tool_name = property(lambda self: self.inner.tool_name)
    tool_spec = property(lambda self: self._spec)
    tool_type = property(lambda self: self.inner.tool_type)

    async def stream(self, tool_use, invocation_state, **kwargs):
        inner = self.inner
        agent = invocation_state["agent"]
        tool_context = ToolContext(tool_use=tool_use, agent=agent, invocation_state=invocation_state)
        use_id = tool_use["toolUseId"]
        args = {k: v for k, v in tool_use["input"].items() if k != "answer"}  # trap 3

        async def call(tool, args):
            result = None
            async for event in tool.stream({**tool_use, "input": args}, invocation_state):
                if isinstance(event, ToolResultEvent):
                    result = event["tool_result"]
            return result

        paused = agent.state.get("paused") or {}
        if use_id in paused:                                                   # trap 1
            round_, result = paused[use_id]["round"], paused[use_id]["result"]
        else:
            round_, result = 0, await call(inner, args)

        while request := input_request(result):
            try:
                answer = tool_context.interrupt(f"input:{round_}", reason=request["question"])  # trap 2
            except InterruptException as e:
                paused[use_id] = {"round": round_, "result": result}
                agent.state.set("paused", paused)
                yield ToolInterruptEvent(tool_use, [e.interrupt])
                return
            result = await call(inner, {**args, "answer": answer})
            round_ += 1

        paused.pop(use_id, None)
        agent.state.set("paused", paused)
        yield ToolResultEvent(result)
```

`ToolInterruptEvent` and `ToolResultEvent` come from `strands.types._events`, which isn't public Strands API, so pin Strands: `strands-agents>=1.68,<2`, the range the library is tested on. `input_request` can be your own or the library's.

---

## Step 3: Serve the pause

The agent pauses and resumes. Now look at it from the outside: the A2A task the user's client sees, through `A2AServer`, while the agent pauses, and after it finishes.

### ⚠️ Trap 4: "Let me check the date.Booked a large room for Friday."

The happy path works. But the final answer reads:

> *Let me check the date.Booked a large room for Friday.*

A task that pauses runs in several turns. The text the model wrote *before* it asked went into the task's output, and the next turn added to it.

![Each turn adds to the task's text, unless the artifact is replaced](diagrams/p1-07-trap4.png)

`A2AServer` runs the agent through Strands' `StrandsA2AExecutor`, and the executor writes the model's text into the task's artifact.

**The fix:** subclass it, give that artifact a fixed id, and each turn replaces it, so the finished task holds only the last turn's answer:

```python
class PausableA2AExecutor(StrandsA2AExecutor):
    async def _stream_agent(self, agent, prompt, invocation_state, updater, stream_state):
        if stream_state is not None:
            stream_state.artifact_id = f"{updater.task_id}-response"
        await super()._stream_agent(agent, prompt, invocation_state, updater, stream_state)
```

While we're in there, the same class overrides `_handle_interrupt_result` so a pause reads well: a text part like `booker asks: Which date?`, next to the data part with the interrupts that a client answers.

For that, the wrapper needs to say more than the question. In the library, the interrupt's `reason` is a dict: the question, its options, and `asked_by`, the name of the agent asking (`["booker"]`). Part 2 shows why that's a list.

`A2AServer` creates its executor itself, with no way to pass another one. So **`PausableA2AServer`** is an `A2AServer` that swaps in this one. Same arguments, one changed class name.

---

## Step 4: The user's side

The UI talks A2A to the booker. Two helpers do the work: `questions(response)` reads the open questions out of an `input-required` task (interrupt id, text, options, who asked), and `answer_message(q, answer)` builds the reply:

```python
{"kind": "message", "role": "user", "messageId": "<new uuid>",
 "contextId": q.context_id, "taskId": q.task_id,
 "parts": [{"kind": "data", "data": {"interruptResponse": {
     "interruptId": q.interrupt_id, "response": "Friday"}}}]}
```

With `send()` posting a JSON-RPC `message/send` to the agent, the whole UI is a loop:

```python
def user_message(text):
    return {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()),
            "parts": [{"kind": "text", "text": text}]}

response = send(user_message("Book a room"))
while open_questions := questions(response):
    q = open_questions[0]                         # one at a time; the agent asks the rest again
    response = send(answer_message(q, input(f"{q.asked_by[0]} asks: {q.text} ")))
```

A paused task accepts only answers, so give the user a **Skip** button: `answer_message(q, skip=True)` answers `{"declined": true}`. The library's `ask_user` turns that into a note telling the model to carry on without the information; with your own, check for it with `is_declined(answer)` from `strands_a2a_hitl.contract`.

---

## All of it, packaged

Everything above is in [strands-a2a-hitl](https://github.com/mlops-pltf/strands-a2a-hitl), under the names we met on the way:

![Where each piece sits](diagrams/p1-08-library.png)

The MCP server gets `ask_user`, with a description that tells models when to use it:

```python
from mcp.server import MCPServer
from strands_a2a_hitl.mcp import add_ask_user

server = MCPServer("tools")
add_ask_user(server)
server.run(transport="streamable-http", port=8000)
```

The agent wraps its tools with `pausable` and is served by `PausableA2AServer`. With `agent_factory`, each A2A conversation gets its own agent, and so its own paused state:

```python
from strands import Agent
from strands.tools.mcp import MCPClient
from strands_a2a_hitl.agent import PausableA2AServer, pausable

def make_agent(context_id):
    return Agent(name="booker", tools=pausable([MCPClient(url="http://localhost:8000/mcp")]))

PausableA2AServer(agent_factory=make_agent, enable_a2a_compliant_streaming=True).serve()
```

And the UI uses `questions` and `answer_message` from `strands_a2a_hitl.client`. Install with `pip install "strands-a2a-hitl[strands,mcp]"`. It works with any Strands agent and adds no agent class. Each of the four traps is handled, and has a test.

Any tool can ask the same way, not only `ask_user`: return `input_required(...)` (from `strands_a2a_hitl.contract`), and act once called again with `answer`. A "confirm before deleting" tool takes a few lines. Just remember trap 1: **a tool that asks is called twice, so no side effects before it has the answer.**

---

## Next: the user talks to someone else

Here's the catch. In a real system, the user rarely talks to the booker. They talk to a **planner**, which consults the booker, maybe through a supervisor. The booker's question has to climb through agents that know nothing about it, and the answer has to find its way back down to the one task that's waiting.

That's [part 2](https://medium.com/@saumalya75/human-in-the-loop-across-a-chain-of-strands-a2a-agents-c5234b521fb1): the question climbs, the answer comes down, and two more traps.

---

## A note on how this was built

I worked through this with Claude. It helped me learn the parts of Strands and A2A I hadn't touched before (how interrupts resume, what the executor does with artifacts), drafted much of the code, and kept asking "what happens if…?". I chose the design, ran it against real agents, and kept only what the tests proved. The traps in this post are the ones we actually hit.
