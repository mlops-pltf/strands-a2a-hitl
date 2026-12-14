# MCP servers

`strands_a2a_hitl.mcp` doesn't import the MCP SDK: it works with any server that has a
`tool(name=, description=)` decorator (`MCPServer` in mcp 2.x, `FastMCP` in mcp 1.x).

## `ask_user`

```python
def ask_user(question: str, options: list[str] | None = None, answer: Any = None) -> dict
def add_ask_user(server, *, name: str = "ask_user", description: str | None = None) -> None
```

```python
from mcp.server import MCPServer
from strands_a2a_hitl.mcp import add_ask_user

server = MCPServer("tools")
add_ask_user(server)
```

Without `answer`, `ask_user` returns an input request; once called with the user's answer it returns `answered`,
or `declined` if the user skipped. When the question had `options` and the answer isn't one of them, `answered`
comes with a `note` telling the model to ask again rather than pick one. The default description tells models to
ask only when they can't go on without the information, one thing at a time, and never to choose for the user,
whether the user declines or gives an answer that doesn't fit. Pass `description=` to change it.

Every agent that can reach the tool can reach the user. If your MCP gateway has per-tool policies, give `ask_user`
one, like any other tool.

## `PeerConsultant`

Consults another A2A agent for an MCP tool, and passes its question on instead of failing when it asks.

```python
class PeerConsultant:
    def __init__(self, transport: Transport, *, secret: bytes | str | Sequence[bytes | str] | None = None,
                 handle_ttl_s: int = 3600): ...

    async def consult(self, peer: str, question: str, *, metadata: dict | None = None,
                      resume: dict | None = None, answer: Any = None) -> dict: ...
    def consult_sync(self, peer: str, question: str, *, metadata=None, resume=None, answer=None) -> dict: ...
    def answer_result(self, peer: str, text: str, result: dict) -> dict: ...
```

```python
from strands_a2a_hitl.mcp import HttpTransport, PeerConsultant

consultant = PeerConsultant(HttpTransport({"booker": "http://booker:9000/"}))


@server.tool()
async def ask_agent(agent: str, question: str, resume: dict | None = None, answer: Any = None) -> dict:
    """Ask another agent. resume, answer: leave empty."""
    return await consultant.consult(agent, question, resume=resume, answer=answer)
```

`consult()`:

- **Without `resume`**: sends `question` to `peer` in a new session. Returns `{"agent": peer, "answer": text}` once
  the peer answers, or, while it waits for the user, an input request with the peer's question, its `asked_by`,
  `agent: peer` and a signed `resume` handle.
- **With `resume` and `answer`**: sends the answer as an `interruptResponse` to the same session, context and task,
  and returns the peer's next reply in the same shapes.

The tool's signature must accept `resume` and `answer`; the agent's `PausableTool` fills them in and hides them from
the model. Keep "leave empty" in the docstring for agents that are not wrapped.

Details:

- **Not blocking the server.** `consult()` runs the transport call in a worker thread, so the MCP server keeps
  serving while a consult waits, including the consulted agent calling the same server. `consult_sync()` is the
  same without the thread, for code that isn't async.
- **One question at a time.** If the peer has several open questions, the first is passed on; Strands asks the
  others again after the answer.
- **Metadata.** `metadata` goes into the A2A message and is kept in the handle, so a resume sends the same metadata
  (e.g. a hop-limit context) without the caller keeping it.
- **Skipped questions.** When the user skipped a question on the way, the answer lists it, so the agent that
  consulted doesn't ask the user the same thing again:
  `{"agent": "state_checker", "answer": "...", "declined": ["Which building?"], "note": "The user chose not to
  answer these questions. Do not ask them again, and don't guess or choose the answers; ..."}`. Every `PeerConsultant` on the path delivers the skip, so
  each agent up the chain learns it. The handle carries the list, signed with the rest.
- **More in the answer.** Override `answer_result()` to add more from the peer's A2A result (e.g. metrics). Answers
  are text only for now.

### Signed resume handles

The `resume` handle travels up through other agents and comes back with the answer, so it is signed with
HMAC-SHA256 and carries an expiry.

- **Secret.** `secret=`, or the environment variable `STRANDS_A2A_HITL_SECRET` (comma-separated). One is required.
  All replicas of an MCP server need the same secret.
- **Expiry.** `handle_ttl_s` (default one hour). It should be no longer than the peers keep a paused task.
- **Rotation.** `secret` may be a list: the first signs, all verify. Add the new secret first and deploy; drop the
  old one once `handle_ttl_s` has passed. Questions open during the change keep working.

### Errors

All are `PeerError`s, with messages a model can pass on as they are.

| Exception | When |
|---|---|
| `PeerError` | the peer returned an error, its task failed, was rejected or cancelled, or it is unreachable or unknown |
| `ResumeRejected` | a `resume` handle that wasn't issued here, was changed, is for another peer, or expired; nothing is sent |
| `QuestionExpired` | the answer couldn't be delivered: the peer no longer has the task (e.g. its session ended) |

The messages are written for models, but the MCP SDK's `MCPServer` passes on only `ToolError` text: anything else
reaches the model as "Error executing tool ask_agent", and the message stays in the server log. So say in
ask_agent's description what to do when it fails, e.g. "tell the user the request didn't go through and to try
again"; without it, a model may ask the user for unrelated details instead.

## Transports

```python
class Transport(Protocol):
    def send(self, peer: str, request: dict, session_id: str) -> dict: ...
```

A transport sends one A2A JSON-RPC request (`message/send`) to a peer and returns the JSON-RPC response.
`session_id` is the same for a consult and its resumes; transports with sticky sessions use it. Raise `PeerError`
when the peer can't be reached.

### `HttpTransport`

```python
class HttpTransport:
    def __init__(self, peers: Mapping[str, str] | Callable[[str], str], *,
                 headers: Mapping[str, str] | None = None, timeout_s: float = 300): ...
```

A2A over plain HTTP. `peers` maps a peer name to its A2A URL: a dict, or a function for registry lookups. `headers`
are sent with every request (e.g. auth). Plain HTTP has no session routing; see [Deployment](deployment.md).

### `AgentCoreTransport`

For agents on Amazon Bedrock AgentCore Runtime: see [Deployment](deployment.md#agentcore-runtime).
