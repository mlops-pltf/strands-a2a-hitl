"""Everything together, over real HTTP:

    user --A2A--> planner (PausableA2AServer) --MCP ask_agent--> PeerConsultant --A2A--> booker (PausableA2AServer)
                                                                                             --MCP ask_user--> ask_user

planner and booker are scripted agents in their own processes; the MCP server (mcp 2.x) runs ask_user and
ask_agent. The test is the user, using strands_a2a_hitl.client.
"""
import json
import urllib.request
import uuid

import pytest
from helpers import free_port, start, stop, wait_for_port

from strands_a2a_hitl.client import answer_message, questions

FINAL = "Booked (pretend): large room on Friday."
BOOKER = [
    ["tool", "ask_user", {"question": "Which date?"}, "Let me check the date."],
    ["tool", "ask_user", {"question": "Which room size?", "options": ["small", "large"]}],
    ["text", FINAL],
]
PLANNER = [
    ["tool", "ask_agent", {"agent": "booker", "question": "Book a meeting room."}, "Asking booker."],
    ["text", f"From booker: {FINAL}"],
]


@pytest.fixture(scope="module")
def planner_url():
    mcp_port, booker_port, planner_port = free_port(), free_port(), free_port()
    mcp_url = f"http://127.0.0.1:{mcp_port}/mcp"
    servers = [start("serve_mcp.py", str(mcp_port), json.dumps({"booker": f"http://127.0.0.1:{booker_port}/"})),
               start("serve_peer.py", "booker", str(booker_port), mcp_url, json.dumps(BOOKER)),
               start("serve_peer.py", "planner", str(planner_port), mcp_url, json.dumps(PLANNER))]
    try:
        for port in (mcp_port, booker_port, planner_port):
            wait_for_port(port)
        yield f"http://127.0.0.1:{planner_port}/"
    finally:
        stop(*servers)


def _send(url: str, message: dict) -> dict:
    body = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send", "params": {"message": message}}
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


def _text(response: dict) -> str:
    result = response["result"]
    return "".join(p.get("text", "") for a in result.get("artifacts") or [] for p in a["parts"] if p["kind"] == "text")


def test_questions_from_a_consulted_agent_reach_the_user(planner_url):
    response = _send(planner_url, {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()),
                                   "parts": [{"kind": "text", "text": "Book a room"}]})
    [date] = questions(response)
    assert (date.text, date.asked_by) == ("Which date?", ["booker", "planner"])
    assert response["result"]["status"]["message"]["parts"][0]["text"] == "booker asks: Which date?"

    response = _send(planner_url, answer_message(date, "Friday"))
    [size] = questions(response)
    assert (size.text, size.options) == ("Which room size?", ["small", "large"])
    assert size.task_id == date.task_id  # the same task, resumed

    response = _send(planner_url, answer_message(size, "large"))
    assert response["result"]["status"]["state"] == "completed"
    assert _text(response) == f"From booker: {FINAL}"  # no "Asking booker." from before the questions


def test_skip_reaches_the_asking_agent(planner_url):
    response = _send(planner_url, {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()),
                                   "parts": [{"kind": "text", "text": "Book a room"}]})
    [date] = questions(response)
    [size] = questions(_send(planner_url, answer_message(date, skip=True)))  # booker carries on without a date
    assert size.text == "Which room size?"
    assert _send(planner_url, answer_message(size, "small"))["result"]["status"]["state"] == "completed"
