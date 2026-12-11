# Deployment

A paused agent waits in its process's memory until the answer comes. So the one thing a deployment must get right
is that **the answer reaches the process that paused**.

| | AgentCore Runtime | ECS / Kubernetes / VMs |
|---|---|---|
| Paused agent's state | in the session's microVM; sticky by `runtimeSessionId` | in one process: route answers by A2A `contextId`, or persist it |
| Consult transport | `AgentCoreTransport` | `HttpTransport` |
| Secret for resume handles | one per MCP server deployment | same |

## AgentCore Runtime

AgentCore runs each runtime session in its own microVM, and routes calls with the same `runtimeSessionId` to it.
`AgentCoreTransport` (extra `[agentcore]`) sends a consult's session id as the `runtimeSessionId`, so a consult and
its resumes reach the same microVM.

```python
class AgentCoreTransport:
    def __init__(self, runtime_arn: Mapping[str, str] | Callable[[str], str], *, region: str | None = None,
                 read_timeout_s: float = 300, client=None): ...
```

```python
from strands_a2a_hitl.agentcore import AgentCoreTransport
from strands_a2a_hitl.mcp import PeerConsultant

consultant = PeerConsultant(AgentCoreTransport(lambda peer: lookup_arn(peer)))
```

`runtime_arn` maps a peer name to its runtime ARN: a dict, or a function (e.g. an Agent Registry lookup). The
caller needs `bedrock-agentcore:InvokeAgentRuntime` on the peers. Pass `client=` to use your own boto3 client.

Serving an agent on AgentCore, build the A2A app with the executor:

```python
from strands_a2a_hitl.agent import PausableA2AExecutor

executor = PausableA2AExecutor(agent_factory=make_agent, enable_a2a_compliant_streaming=True)
# serve it on 0.0.0.0:9000 with your A2A app, as for StrandsA2AExecutor
```

Things to check:

- **Idle timeout.** A session that waits for the user is idle. If the runtime's idle timeout ends it first, the
  answer fails with `QuestionExpired`. Set the timeout to how long a question may wait, and `handle_ttl_s` no longer.
- **Cost.** A parked session holds its microVM until the idle timeout.
- **Who may ask.** With an AgentCore Gateway, give `ask_user` its own Cedar policy and run the policy engine in
  `ENFORCE`; in `LOG_ONLY` every agent can still call it.

Discovery (finding a peer's ARN, the Gateway's URL) and Gateway auth stay with your application.

## ECS, Kubernetes, VMs

With one replica per agent, `HttpTransport` and `PausableA2AServer` work as they are.

With several replicas behind a load balancer, an answer can reach a replica that never saw the question. Either:

- **Route by A2A `contextId`** (sticky sessions on the agent's load balancer), so every message of a conversation
  reaches the same replica; or
- **Keep agent state outside the process**: a Strands session manager and a persistent A2A task store, so any
  replica can resume.

The MCP server needs neither: it keeps nothing between a consult and its resume, because the handle carries it.

## The secret

Every replica of an MCP server that uses `PeerConsultant` needs the same secret (`STRANDS_A2A_HITL_SECRET`, or
`secret=`). Keep it in your secrets manager. To rotate it, see
[Signed resume handles](mcp-servers.md#signed-resume-handles).
