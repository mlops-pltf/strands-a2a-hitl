# Agents

`strands_a2a_hitl.agent` (extra `[strands]`) works with any Strands `Agent`: there is no agent class to inherit
from. Two changes make an agent able to ask:

```python
from strands import Agent
from strands.tools.mcp import MCPClient
from strands_a2a_hitl.agent import PausableA2AServer, pausable

def make_agent(context_id):
    return Agent(name="booker", model=model, tools=pausable([my_tool, MCPClient(url=MCP_URL)]))

PausableA2AServer(agent_factory=make_agent, enable_a2a_compliant_streaming=True).serve()
```

1. **Wrap the tools** with `pausable()`, so any of them can pause the agent.
2. **Serve with `PausableA2AServer`** instead of `A2AServer`, so a pause shows as `input-required` with the question.

The agent's `name` appears in `asked_by` and in the question text ("booker asks: ..."), so give each agent one.

## `pausable(tools)`

```python
def pausable(tools: Iterable[Any]) -> list[Any]
```

Wraps each tool in `PausableTool` and each tool provider (e.g. an `MCPClient`) in `PausableToolProvider`. Anything
else is passed through, and tools already wrapped are left as they are, so wrapping twice is harmless. Wrapping a
tool that never asks changes nothing.

## `PausableTool`

```python
class PausableTool(AgentTool):
    def __init__(self, inner: AgentTool): ...
```

Wraps one tool. When its result is an input request, the agent pauses (a Strands interrupt); on the answer, the
tool is called again with `answer`, and with `resume` if the request had one.

- **`resume` and `answer` are hidden.** They are removed from the tool's schema and from the model's input: only the
  user answers.
- **Calls are not repeated.** Strands runs an interrupted tool again from the top on resume. The last result and its
  round number are kept in `agent.state` (key `strands_a2a_hitl.paused`, by `toolUseId`), so the tool is called
  once per round.
- **Interrupt names** are `input:<round>`; a tool can ask several times in a row.
- **The interrupt reason** is the request's `question` and `options`, and its `asked_by` with this agent's name
  appended: `["booker"]` at the asking agent, `["booker", "planner"]` one hop up.

The name, spec and type are the inner tool's, apart from the hidden fields.

## `PausableToolProvider` and `PausableMCPClient`

```python
class PausableToolProvider(ToolProvider):
    def __init__(self, inner: ToolProvider): ...

class PausableMCPClient(MCPClient):
    """Same arguments as MCPClient."""
```

Both load their tools as `PausableTool`s. `pausable()` uses `PausableToolProvider` for providers you already have;
`PausableMCPClient` is the same thing when you create the client yourself.

## `PausableA2AServer`

```python
class PausableA2AServer(A2AServer):
    """Same arguments as A2AServer."""
    executor_class = PausableA2AExecutor
```

An `A2AServer` that serves with `PausableA2AExecutor`. It exists because `A2AServer` creates its executor itself;
it keeps the agent or `agent_factory`, the streaming mode and `max_contexts` you passed.

Use `agent_factory` when the server talks to more than one user or conversation: each A2A context gets its own
agent, and so its own paused state.

## `PausableA2AExecutor`

```python
class PausableA2AExecutor(StrandsA2AExecutor):
    """Same arguments as StrandsA2AExecutor."""
    def question_text(self, reason: dict) -> str: ...
    async def on_pause(self, result, updater) -> None: ...
```

For when you build the A2A app yourself (e.g. on AgentCore, see [Deployment](deployment.md)).

- **A pause becomes A2A `input-required`.** The status message has a text part with each question
  (`question_text`) and Strands' data part `{"interrupts": [{"interruptId", "name", "reason"}]}`, which a client
  answers with an `interruptResponse` ([Clients and UIs](clients.md)).
- **One answer per task.** With A2A-compliant streaming, the task's text artifact has a fixed id and is replaced each
  turn, so a task that paused and resumed holds the last turn's answer only.

### Customising

`question_text(reason)` decides how a question reads. The default is `"booker (via planner) asks: Which date?"`,
followed by `Options: a | b` when there are options. The last agent in `asked_by` serves the user, so it is left
out.

`on_pause(result, updater)` is called when the agent pauses, before the task becomes `input-required`. Override it to
send progress events, record metrics, or notify someone.

```python
class MyExecutor(PausableA2AExecutor):
    def question_text(self, reason):
        return f"[{reason['asked_by'][0]}] {reason['question']}"

    async def on_pause(self, result, updater):
        log.info("waiting for the user", extra={"task": updater.task_id})

class MyServer(PausableA2AServer):
    executor_class = MyExecutor
```

Serve with `MyServer(...)` as you would with `PausableA2AServer`, or pass `MyExecutor(...)` to your own A2A app.

## Tools that ask

Any tool can ask the user, not only `ask_user`: return an input request, and act once called again with `answer`.

```python
from strands import tool
from strands_a2a_hitl.contract import answered, declined, input_required, is_declined


@tool
def delete_files(pattern: str, answer: str | None = None) -> dict:
    """Delete files matching pattern. answer: leave empty."""
    if answer is None:
        return input_required(f"Delete all files matching {pattern}?", ["yes", "no"])
    if is_declined(answer) or answer != "yes":
        return declined("The user did not confirm. Nothing was deleted.")
    ...  # delete
    return answered("Deleted.")
```

!!! warning "Called twice"
    A tool that asks is called again with the answer. It must not have side effects before it has the answer.

The same works for MCP tools: return the input request as the tool's result (structured content or JSON text).
