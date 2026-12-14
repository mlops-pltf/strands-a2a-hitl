import asyncio
import threading

import pytest

from strands_a2a_hitl.contract import DECLINED, INPUT_TYPE
from strands_a2a_hitl.mcp import (
    ASK_USER_DESCRIPTION,
    DECLINED_NOTE,
    HttpTransport,
    PeerConsultant,
    PeerError,
    QuestionExpired,
    ResumeRejected,
    add_ask_user,
    ask_user,
)


def test_ask_user():
    assert ask_user("Which date?", ["Fri"]) == {"type": INPUT_TYPE, "status": "input_required",
                                                "question": "Which date?", "options": ["Fri"]}
    assert ask_user("q", answer="Fri")["answer"] == "Fri"
    assert "note" not in ask_user("Which size?", ["small", "large"], answer="Large ")
    off = ask_user("Which size?", ["small", "large"], answer="purple")
    assert "not one of the options (small, large)" in off["note"]
    assert ask_user("q", answer=DECLINED)["status"] == "declined"


def test_add_ask_user_on_any_server_with_a_tool_decorator():
    registered = {}

    class Server:
        def tool(self, name=None, description=None):
            def register(fn):
                registered[name] = (fn, description)
                return fn
            return register

    add_ask_user(Server())
    assert registered["ask_user"] == (ask_user, ASK_USER_DESCRIPTION)


class Peer:
    """A fake A2A peer behind a transport: asks `asks` questions, then answers. Records every request."""

    def __init__(self, asks=("Which date?", "Which size?")):
        self.asks = list(asks)
        self.requests = []
        self.threads = set()

    def send(self, peer, request, session_id):
        self.requests.append((peer, request, session_id))
        self.threads.add(threading.get_ident())
        result = {"kind": "task", "id": "t1", "contextId": "c1"}
        if self.asks:
            question = self.asks.pop(0)
            interrupts = [{"interruptId": f"i{len(self.requests)}", "name": "input:0",
                           "reason": {"question": question, "options": ["a", "b"], "asked_by": ["booker"]}},
                          {"interruptId": "other", "name": "x", "reason": {"question": "later"}}]
            result["status"] = {"state": "input-required", "message": {"parts": [
                {"kind": "text", "text": f"booker asks: {question}"},
                {"kind": "data", "data": {"interrupts": interrupts}}]}}
        else:
            result["status"] = {"state": "completed"}
            result["artifacts"] = [{"artifactId": "r", "parts": [{"kind": "text", "text": "Booked."}]}]
        return {"jsonrpc": "2.0", "id": request["id"], "result": result}


def test_questions_pass_through_and_answers_reach_the_same_task():
    peer = Peer()
    consultant = PeerConsultant(peer, secret="s1")
    first = consultant.consult_sync("booker", "Book a room", metadata={"hop": 1})
    assert (first["status"], first["question"], first["options"], first["asked_by"], first["agent"]) == (
        "input_required", "Which date?", ["a", "b"], ["booker"], "booker")

    second = consultant.consult_sync("booker", "Book a room", resume=first["resume"], answer="Friday")
    assert second["question"] == "Which size?"
    done = consultant.consult_sync("booker", "Book a room", resume=second["resume"], answer=DECLINED)
    assert done == {"agent": "booker", "answer": "Booked.", "declined": ["Which size?"], "note": DECLINED_NOTE}

    (_, ask, session), (_, resumed, session2), (_, resumed2, session3) = peer.requests
    assert ask["params"]["message"]["parts"] == [{"kind": "text", "text": "Book a room"}]
    assert session == session2 == session3 and len(session) >= 33
    message = resumed["params"]["message"]
    assert (message["contextId"], message["taskId"], message["metadata"]) == ("c1", "t1", {"hop": 1})
    assert message["parts"] == [{"kind": "data", "data": {"interruptResponse": {"interruptId": "i1",
                                                                                "response": "Friday"}}}]
    assert resumed2["params"]["message"]["parts"][0]["data"]["interruptResponse"]["response"] == DECLINED


def test_declined_questions_are_reported_with_the_answer():
    consultant = PeerConsultant(Peer(asks=("Which building?", "Which date?", "Which size?")), secret="s1")
    building = _question(consultant)
    date = consultant.consult_sync("booker", "x", resume=building["resume"], answer=DECLINED)
    size = consultant.consult_sync("booker", "x", resume=date["resume"], answer="Friday")
    assert size["resume"]["declined"] == ["Which building?"]  # carried, signed, in the handle
    done = consultant.consult_sync("booker", "x", resume=size["resume"], answer=DECLINED)
    assert done["declined"] == ["Which building?", "Which size?"] and done["answer"] == "Booked."
    answered = PeerConsultant(Peer(asks=("Which date?",)), secret="s1")
    assert "declined" not in answered.consult_sync("booker", "x", resume=_question(answered)["resume"], answer="Fri")


def _question(consultant):
    return consultant.consult_sync("booker", "Book a room")


def test_resume_handles_are_checked():
    consultant = PeerConsultant(Peer(), secret="s1")
    handle = _question(consultant)["resume"]
    for bad in ({**handle, "task_id": "someone-elses"}, {**handle, "sig": "0" * 64}, {"no": "sig"}):
        with pytest.raises(ResumeRejected):
            consultant.consult_sync("booker", "x", resume=bad, answer="Friday")
    with pytest.raises(ResumeRejected, match="another agent"):
        consultant.consult_sync("payments", "x", resume=handle, answer="Friday")
    expired = PeerConsultant(Peer(), secret="s1", handle_ttl_s=-1)
    with pytest.raises(ResumeRejected, match="expired"):
        expired.consult_sync("booker", "x", resume=_question(expired)["resume"], answer="Friday")


def test_secret_rotation():
    old = _question(PeerConsultant(Peer(), secret="old"))["resume"]
    rotating = PeerConsultant(Peer(), secret=["new", "old"])
    assert rotating.consult_sync("booker", "x", resume=old, answer="Fri")["status"] == "input_required"
    assert PeerConsultant(Peer(), secret="new,old")._secrets == [b"new", b"old"]
    with pytest.raises(ResumeRejected):
        PeerConsultant(Peer(), secret="new").consult_sync("booker", "x", resume=old, answer="Fri")


def test_a_secret_is_required(monkeypatch):
    monkeypatch.delenv("STRANDS_A2A_HITL_SECRET", raising=False)
    with pytest.raises(ValueError):
        PeerConsultant(Peer())
    monkeypatch.setenv("STRANDS_A2A_HITL_SECRET", "a,b")
    assert PeerConsultant(Peer())._secrets == [b"a", b"b"]


def test_answer_to_a_lost_task_is_reported_as_expired():
    class Gone(Peer):
        def send(self, peer, request, session_id):
            if "contextId" in request["params"]["message"]:
                return {"jsonrpc": "2.0", "id": request["id"], "error": {"code": -32001, "message": "Task not found"}}
            return super().send(peer, request, session_id)

    consultant = PeerConsultant(Gone(), secret="s1")
    with pytest.raises(QuestionExpired, match="start again"):
        consultant.consult_sync("booker", "x", resume=_question(consultant)["resume"], answer="Fri")


def test_peer_failures():
    class Failing(Peer):
        def send(self, peer, request, session_id):
            return {"jsonrpc": "2.0", "id": request["id"], "result": {"status": {"state": "failed"}}}

    with pytest.raises(PeerError, match="task failed"):
        PeerConsultant(Failing(), secret="s").consult_sync("booker", "x")
    with pytest.raises(PeerError, match="No agent named"):
        HttpTransport({}).send("nobody", {}, "s")


def test_consult_waits_in_a_worker_thread():
    peer = Peer(asks=())
    result = asyncio.run(PeerConsultant(peer, secret="s").consult("booker", "hi"))
    assert result["answer"] == "Booked."
    assert threading.get_ident() not in peer.threads
