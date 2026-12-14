# strands-a2a-hitl

Human-in-the-loop for chains of [Strands](https://strandsagents.com) agents over A2A: any agent, at any depth,
can pause and ask the user a question; the answer comes back to that agent, which carries on.

Status: **in development, not released.**

```mermaid
sequenceDiagram
    actor U as User
    participant P as planner
    participant M as MCP server
    participant B as booker
    U->>P: Book a room
    P->>M: ask_agent(booker)
    M->>B: A2A message
    B->>M: ask_user("Which date?")
    M-->>B: input required
    Note over B: pauses
    B-->>M: question
    M-->>P: question + signed resume handle
    Note over P: pauses
    P-->>U: "booker asks: Which date?"
    U->>P: Friday
    P->>M: ask_agent(resume, answer)
    M->>B: answer (same session, context, task)
    Note over B: carries on
    B-->>P: Booked for Friday.
    P-->>U: From booker: Booked for Friday.
```

No model sees the pause or handles ids, and it works for any chain: a supervisor and specialists, peers consulting
each other, or a single agent.

## Install

```sh
pip install "strands-a2a-hitl[strands]"      # agents
pip install "strands-a2a-hitl[mcp]"          # MCP servers (contract, client and mcp need nothing else)
pip install "strands-a2a-hitl[agentcore]"    # consulting agents on Amazon Bedrock AgentCore Runtime
```

## Quick start

**1. Give your MCP server an `ask_user` tool.**

```python
from mcp.server import MCPServer                # mcp 1.x: from mcp.server.fastmcp import FastMCP
from strands_a2a_hitl.mcp import add_ask_user

server = MCPServer("tools")
add_ask_user(server)
```

**2. Make the agent's tools pausable, and serve it over A2A.**

```python
from strands import Agent
from strands.tools.mcp import MCPClient
from strands_a2a_hitl.agent import PausableA2AServer, pausable

def make_agent(context_id):
    return Agent(name="booker", model=model, tools=pausable([MCPClient(url=MCP_URL)]))

PausableA2AServer(agent_factory=make_agent, enable_a2a_compliant_streaming=True).serve()
```

That is all an agent needs. When it calls `ask_user`, its A2A task becomes `input-required` with the question.

**3. Agents that consult agents: pass their questions on.**

```python
from strands_a2a_hitl.mcp import HttpTransport, PeerConsultant

consultant = PeerConsultant(HttpTransport({"booker": "http://booker:9000/"}), secret=SECRET)

@server.tool()
async def ask_agent(agent: str, question: str, resume: dict | None = None, answer=None) -> dict:
    """Ask another agent. resume, answer: leave empty."""
    return await consultant.consult(agent, question, resume=resume, answer=answer)
```

If `booker` asks the user something, the agent that called `ask_agent` pauses with the same question, and the
answer goes back to `booker`. This works across any number of hops.

**4. Answer from a UI or a script.**

```python
from strands_a2a_hitl.client import answer_message, questions

response = send(user_message("Book a room"))
while open_questions := questions(response):
    q = open_questions[0]
    response = send(answer_message(q, input(f"{q.asked_by[0]} asks: {q.text} ")))   # or skip=True
```

## Your own tools can ask too

Any tool, MCP or local, asks by returning an input request, and acts once it is called again with `answer`:

```python
from strands import tool
from strands_a2a_hitl.contract import answered, input_required

@tool
def book_room(date: str = "", answer: str | None = None) -> dict:
    """Book a room. answer: leave empty."""
    if not date and answer is None:
        return input_required("Which date?", ["Friday", "Monday"])
    return answered(f"Booked for {date or answer}.")
```

Such a tool is called twice, so it must not have side effects before it has the answer.

## Example: three agents in a chain

[examples/chain](examples/chain) runs planner > booker > state_checker with one MCP server, and a terminal chat
that shows each question with the chain of agents that asked it. `python examples/chain/run.py --scripted` checks
the wiring without a model; with a real one, put any OpenAI-compatible endpoint in `examples/chain/.env`. One way
to get one is [runpod-llm](https://runpod-llm.readthedocs.io/), which starts a private vLLM server on a RunPod GPU
(`runpod-llm up > examples/chain/.env`). [TESTING.md](examples/chain/TESTING.md) lists the scenarios and what live
runs with Qwen3-32B found.

## How it works

| Piece | Module | Role |
|---|---|---|
| Input request | `contract` | `{"type": "strands-a2a-hitl.input/v1", "status": "input_required", "question", "options", "asked_by"}` |
| `PausableTool` | `agent` | turns an input request into a Strands interrupt; on the answer, calls the tool again with `answer` |
| `PausableA2AExecutor` | `agent` | serves the pause as A2A `input-required` with the question and Strands' `interrupts` data part |
| `PeerConsultant` | `mcp` | consults a peer over A2A; passes its question on with a signed `resume` handle; delivers the answer |
| `questions`, `answer_message` | `client` | read questions from an A2A response; build the `interruptResponse` (or a skip) |

Details that keep it correct:

- Only the user answers: `resume` and `answer` are hidden from the model and removed from its input.
- A tool is never called twice for the same step: Strands re-runs a tool on resume, so its last result is kept.
- Resume handles are HMAC-signed and expire; `secret` can be a list for rotation (the first signs, all verify).
- One question at a time: of several open questions the first is passed on; the agent asks the others again.
- The consult waits in a worker thread, so the MCP server keeps serving while a consulted agent calls it.
- A task that pauses holds only its last turn's answer, not what the model wrote before it asked.

## Where the paused state lives

A paused agent waits in its process's memory until the answer comes.

- **AgentCore Runtime**: each session has its own microVM; use `strands_a2a_hitl.agentcore.AgentCoreTransport`,
  which keeps one `runtimeSessionId` per consult so the answer reaches the right microVM.
- **ECS, Kubernetes, VMs**: with several replicas, route by A2A `contextId`, or store agent state outside the
  process (a Strands session manager and a persistent A2A task store).

## Compatibility

Python 3.10+, `strands-agents` 1.68 to <2. The `agent` module relies on Strands internals
(`strands.types._events`, two methods of `StrandsA2AExecutor`); CI tests the oldest and newest supported versions.

## License

[Apache-2.0](LICENSE).

## Development

```sh
uv venv && uv pip install -e ".[dev]"
ruff check . && pytest
uv pip install -e ".[docs]" && mkdocs serve    # docs at http://127.0.0.1:8000
```
