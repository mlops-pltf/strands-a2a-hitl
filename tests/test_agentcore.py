import io
import json

import boto3
import pytest
from botocore.stub import Stubber

from strands_a2a_hitl.agentcore import AgentCoreTransport
from strands_a2a_hitl.mcp import PeerConsultant, PeerError

ARN = "arn:aws:bedrock-agentcore:eu-central-1:123456789012:runtime/booker_dev-abc"


def _client():
    return boto3.client("bedrock-agentcore", region_name="eu-central-1", aws_access_key_id="x",
                        aws_secret_access_key="x")


def _reply(result: dict) -> dict:
    return {"response": io.BytesIO(json.dumps({"jsonrpc": "2.0", "id": "1", "result": result}).encode()),
            "contentType": "application/json", "statusCode": 200, "runtimeSessionId": "s" * 36}


def test_a_consult_and_its_answer_use_the_same_runtime_session():
    client = _client()
    question = {"kind": "task", "id": "t1", "contextId": "c1", "status": {"state": "input-required", "message": {
        "parts": [{"kind": "data", "data": {"interrupts": [{"interruptId": "i1", "reason": {"question": "Date?"}}]}}]}}}
    done = {"kind": "task", "id": "t1", "contextId": "c1", "status": {"state": "completed"},
            "artifacts": [{"artifactId": "r", "parts": [{"kind": "text", "text": "Booked."}]}]}
    sessions = []
    with Stubber(client) as stub:
        for result in (question, done):
            stub.add_response("invoke_agent_runtime", _reply(result))
        client.meta.events.register("provide-client-params.bedrock-agentcore.InvokeAgentRuntime",
                                    lambda params, **_: sessions.append((params["agentRuntimeArn"],
                                                                         params["runtimeSessionId"])))
        consultant = PeerConsultant(AgentCoreTransport({"booker": ARN}, client=client), secret="s")
        asked = consultant.consult_sync("booker", "Book a room")
        assert asked["question"] == "Date?"
        assert consultant.consult_sync("booker", "x", resume=asked["resume"], answer="Friday")["answer"] == "Booked."
    assert sessions[0] == sessions[1] and sessions[0][0] == ARN and len(sessions[0][1]) >= 33


def test_unknown_peer():
    with pytest.raises(PeerError, match="No agent named"):
        AgentCoreTransport({}, client=_client()).send("nobody", {}, "s" * 36)
