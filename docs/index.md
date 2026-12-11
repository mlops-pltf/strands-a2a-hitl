# strands-a2a-hitl

Human-in-the-loop for chains of [Strands](https://strandsagents.com) agents over A2A: any agent, at any depth,
can pause and ask the user a question. The answer comes back to that agent, which carries on where it stopped.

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

The user talks to one agent. Agents in between pass the question up and the answer down without involving their
models: no model sees the pause, and no model handles ids. It works for any chain: a supervisor and specialists,
peers consulting each other, or a single agent.

You get:

- **An `ask_user` tool** for any MCP server, with a description that tells models when to use it.
- **Pausable tools**: wrap an agent's tools (or its `MCPClient`) and any of them can pause the agent until the user
  answers. Your own tools can ask too.
- **A2A serving** that shows a pause as `input-required` with the question, and resumes on the answer.
- **`PeerConsultant`** for MCP tools that consult other agents: when the consulted agent asks, the question is
  passed on with a signed, expiring resume handle, and the answer is delivered back to it.
- **A client helper** for UIs and scripts: read the open questions, build the answer (or a skip).
- **An AgentCore Runtime transport**, so an answer reaches the microVM that holds the paused agent.

!!! note "Status"
    In development, not released. The API may change before 1.0.

## Install

```sh
pip install "strands-a2a-hitl[strands]"      # agents
pip install "strands-a2a-hitl[mcp]"          # MCP servers (contract, client and mcp need nothing else)
pip install "strands-a2a-hitl[agentcore]"    # consulting agents on Amazon Bedrock AgentCore Runtime
```

| Module | For | Needs |
|---|---|---|
| `strands_a2a_hitl.contract` | the wire format, shared by everything below | nothing |
| `strands_a2a_hitl.client` | UIs and callers: read questions, build answers | nothing |
| `strands_a2a_hitl.mcp` | MCP servers: `ask_user`, consulting agents that may ask | nothing (an MCP server for `add_ask_user`) |
| `strands_a2a_hitl.agent` | Strands agents: pausing, serving | `strands-agents[a2a]` (extra `[strands]`) |
| `strands_a2a_hitl.agentcore` | consulting agents on AgentCore Runtime | `boto3` (extra `[agentcore]`) |

Next: [Getting started](getting-started.md).
