"""A PeerConsultant transport for agents on Amazon Bedrock AgentCore Runtime (extra: agentcore).

AgentCore runs each runtime session in its own microVM. The consult's session id is sent as runtimeSessionId, so
the answer to a question reaches the microVM that holds the paused agent. How peers are found (their runtime ARNs)
stays with the application, e.g. an Agent Registry lookup.
"""
import json
from collections.abc import Callable, Mapping

import boto3
from botocore.config import Config

from .mcp import PeerError


class AgentCoreTransport:
    """InvokeAgentRuntime as a Transport. `runtime_arn` maps a peer name to its runtime ARN (a mapping or a
    function)."""

    def __init__(self, runtime_arn: Mapping[str, str] | Callable[[str], str], *, region: str | None = None,
                 read_timeout_s: float = 300, client=None):
        self._arn = runtime_arn if callable(runtime_arn) else runtime_arn.__getitem__
        self._client = client or boto3.client(
            "bedrock-agentcore", region_name=region,
            config=Config(read_timeout=read_timeout_s, retries={"mode": "adaptive", "max_attempts": 5}),
        )

    def send(self, peer: str, request: dict, session_id: str) -> dict:
        try:
            arn = self._arn(peer)
        except KeyError:
            raise PeerError(f"No agent named {peer!r}") from None
        try:
            response = self._client.invoke_agent_runtime(
                agentRuntimeArn=arn,
                runtimeSessionId=session_id,  # sticky: a consult and its resumes reach the same session
                contentType="application/json",
                accept="application/json",
                payload=json.dumps(request).encode(),
            )
        except self._client.exceptions.ClientError as exc:
            raise PeerError(f"{peer} could not be invoked: {exc}") from exc
        return json.loads(response["response"].read())
