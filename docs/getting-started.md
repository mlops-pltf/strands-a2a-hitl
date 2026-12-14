# Getting started

Two agents and one MCP server, all on your machine: `booker` books rooms and asks the user what it needs;
`planner` is the agent the user talks to, and consults `booker`.

```mermaid
flowchart LR
    U[you] -- "A2A :9000" --> P[planner]
    P -- "MCP ask_agent" --> M[tools.py :8000]
    M -- "A2A :9001" --> B[booker]
    B -- "MCP ask_user" --> M
```

```sh
pip install "strands-a2a-hitl[strands,mcp]"
export STRANDS_A2A_HITL_SECRET=$(python -c "import secrets; print(secrets.token_hex(32))")
```

The secret signs the resume handles of questions passed on between agents ([details](mcp-servers.md#signed-resume-handles)).

## 1. The MCP server

`ask_user` lets an agent ask the user; `ask_agent` lets it consult another agent and passes that agent's questions
on.

```python title="tools.py"
from typing import Any

from mcp.server import MCPServer                # mcp 1.x: from mcp.server.fastmcp import FastMCP
from strands_a2a_hitl.mcp import HttpTransport, PeerConsultant, add_ask_user

server = MCPServer("tools")
add_ask_user(server)

consultant = PeerConsultant(HttpTransport({"booker": "http://127.0.0.1:9001/"}))  # secret from the environment


@server.tool()
async def ask_agent(agent: str, question: str, resume: dict | None = None, answer: Any = None) -> dict:
    """Ask another agent a question and get its answer.

    If this tool fails, tell the user the request didn't go through and to try again.

    Args:
        agent: The agent's name.
        question: A complete, self-contained question.
        resume: Leave empty.
        answer: Leave empty.
    """
    return await consultant.consult(agent, question, resume=resume, answer=answer)


server.run(transport="streamable-http", port=8000)   # http://127.0.0.1:8000/mcp
```

`resume` and `answer` are filled in by the agent's wrapper, never by its model; the docstring says "leave empty"
so the model doesn't try.

## 2. The agents

Each agent wraps its tools with `pausable()` and is served with `PausableA2AServer` instead of `A2AServer`.

```python title="agent.py"
import sys

from strands import Agent
from strands.tools.mcp import MCPClient
from strands_a2a_hitl.agent import PausableA2AServer, pausable

name, port = sys.argv[1], int(sys.argv[2])
PROMPTS = {
    "booker": "You book meeting rooms. Ask the user for the date and the room size if you don't have them.",
    "planner": "You help the user plan. Ask the agent 'booker' to book rooms.",
}


def make_agent(context_id):
    tools = MCPClient(url="http://127.0.0.1:8000/mcp")
    return Agent(name=name, description=PROMPTS[name], system_prompt=PROMPTS[name], tools=pausable([tools]))


PausableA2AServer(agent_factory=make_agent, port=port, enable_a2a_compliant_streaming=True).serve()
```

The agent uses Strands' default model (Amazon Bedrock); pass `model=` to use another one.

```sh
python tools.py &
python agent.py booker 9001 &
python agent.py planner 9000 &
```

## 3. Talk to it

Any A2A client works. With the `client` helpers, the loop is: send, and while there are open questions, answer
the first one.

```python title="chat.py"
import json
import urllib.request
import uuid

from strands_a2a_hitl.client import answer_message, questions


def send(message: dict) -> dict:
    body = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send", "params": {"message": message}}
    request = urllib.request.Request("http://127.0.0.1:9000/", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=300) as response:
        return json.load(response)


response = send({"kind": "message", "role": "user", "messageId": str(uuid.uuid4()),
                 "parts": [{"kind": "text", "text": "Book a meeting room"}]})
while open_questions := questions(response):
    q = open_questions[0]
    options = f" {q.options}" if q.options else ""
    reply = input(f"{q.asked_by[0]} asks: {q.text}{options} (empty to skip) ")
    response = send(answer_message(q, reply) if reply else answer_message(q, skip=True))

result = response["result"]
print("".join(p.get("text", "") for a in result.get("artifacts") or [] for p in a["parts"] if p["kind"] == "text"))
```

With a real model, the questions and the final text are its own words; something like:

```text
$ python chat.py
booker asks: Which date should the room be booked for? (empty to skip) Friday
booker asks: Which room size? ['small', 'medium', 'large'] (empty to skip) large
I've asked booker: a large room is booked for Friday.
```

The question came from `booker`, two hops down; `planner` paused with it and passed the answer back. Neither
model saw ids or the answer's route.

## 4. Your own tools can ask too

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

Wrap it like any other tool: `Agent(tools=pausable([book_room]))`.

!!! warning "Called twice"
    A tool that asks is called again with the answer. It must not have side effects before it has the answer.

## A complete example

[examples/chain](https://github.com/mlops-pltf/strands-a2a-hitl/tree/main/examples/chain) puts all of this
together: planner > booker > state_checker, one MCP server, and a terminal chat that shows each question with
`asked_by`. Run it with scripted models (`python examples/chain/run.py --scripted`, no model needed) or with any
OpenAI-compatible endpoint in `examples/chain/.env`. [runpod-llm](https://runpod-llm.readthedocs.io/) is one way to
get one: it starts a private vLLM server on a RunPod GPU and prints the settings
(`runpod-llm up > examples/chain/.env`). `examples/chain/scenarios.py` plays the test scenarios (skips, answers that
don't fit, questions two hops down) without typing.

Next: [How it works](how-it-works.md).
