"""For MCP servers: the ask_user tool, and consulting A2A agents that may ask the user (PeerConsultant).

Nothing here imports the MCP SDK: add_ask_user works with any server that has a `tool(name=, description=)`
decorator (FastMCP in mcp 1.x, MCPServer in mcp 2.x).
"""
import asyncio
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from .contract import answered, declined, input_required, is_declined

SECRET_ENV = "STRANDS_A2A_HITL_SECRET"  # comma-separated; the first signs, all verify
HANDLE_VERSION = 1
DECLINED_NOTE = ("The user chose not to answer these questions. Do not ask them again, and don't guess or choose the "
                 "answers; carry on without them, or say what is missing.")

ASK_USER_DESCRIPTION = """Ask the user a question and wait for the answer.

Use it only when you cannot go on without information that only the user has. Ask one thing at a time.
The user may decline to answer; then carry on without the information, or say what is missing. Never choose
for the user: not when they decline, and not when an answer doesn't fit (then ask again).

Args:
    question: The question, complete and self-contained, e.g. "Which date should the room be booked for?".
    options: The possible answers, when there are only a few, e.g. ["small", "medium", "large"].
    answer: Leave empty; filled in with the user's answer.
"""


# ---------------------------------------------------------------------------
# ask_user
# ---------------------------------------------------------------------------

def ask_user(question: str, options: list[str] | None = None, answer: Any = None) -> dict:
    """The ask_user tool: an input request until called with the user's answer, then answered or declined.

    An answer that isn't one of the options comes back with a note, so the model asks again instead of choosing."""
    if answer is None:
        return input_required(question, options)
    if is_declined(answer):
        return declined()
    result = answered(answer)
    if options and str(answer).strip().lower() not in {str(o).strip().lower() for o in options}:
        result["note"] = (f"This answer is not one of the options ({', '.join(map(str, options))}). Unless it clearly "
                          "means one of them, ask again or say what is missing; never choose for the user.")
    return result


def add_ask_user(server: Any, *, name: str = "ask_user", description: str | None = None) -> None:
    """Register ask_user on an MCP server (FastMCP or MCPServer)."""
    server.tool(name=name, description=description or ASK_USER_DESCRIPTION)(ask_user)


# ---------------------------------------------------------------------------
# Transports
# ---------------------------------------------------------------------------

class Transport(Protocol):
    def send(self, peer: str, request: dict, session_id: str) -> dict:
        """Send one A2A JSON-RPC request (message/send) to `peer` and return the JSON-RPC response.

        `session_id` is the same for a consult and its resumes; transports with sticky sessions use it.
        """


class HttpTransport:
    """A2A over plain HTTP. `peers` maps a peer name to its A2A URL (a mapping or a function)."""

    def __init__(self, peers: Mapping[str, str] | Callable[[str], str], *, headers: Mapping[str, str] | None = None,
                 timeout_s: float = 300):
        self._url = peers if callable(peers) else peers.__getitem__
        self.headers = {"Content-Type": "application/json", **(headers or {})}
        self.timeout_s = timeout_s

    def send(self, peer: str, request: dict, session_id: str) -> dict:
        try:
            url = self._url(peer)
        except KeyError:
            raise PeerError(f"No agent named {peer!r}") from None
        http_request = urllib.request.Request(url, data=json.dumps(request).encode(), headers=self.headers)
        try:
            with urllib.request.urlopen(http_request, timeout=self.timeout_s) as response:
                return json.load(response)
        except urllib.error.URLError as exc:
            raise PeerError(f"{peer} is not reachable: {exc}") from exc


# ---------------------------------------------------------------------------
# PeerConsultant
# ---------------------------------------------------------------------------

class PeerError(RuntimeError):
    """The peer could not answer (error, failed task, not reachable). The message can go to a model as-is."""


class QuestionExpired(PeerError):
    """The answer could not be delivered: the peer no longer has the task that asked (e.g. its session ended)."""


class ResumeRejected(PeerError):
    """A resume handle that was not issued by this consultant, was changed, is for another peer, or expired."""


class PeerConsultant:
    """Consults other A2A agents for an MCP tool, and passes their questions on instead of failing.

    consult() returns the peer's answer, or, while the peer waits for the user, an input request with a signed
    `resume` handle. Called again with that handle and the user's answer, it sends the answer to the same session,
    context and task, and returns the peer's next reply.

    Questions the user skipped on the way are listed in the answer ("declined", with a note), so the agent that
    consulted doesn't ask the user the same thing again.
    """

    def __init__(self, transport: Transport, *, secret: bytes | str | Sequence[bytes | str] | None = None,
                 handle_ttl_s: int = 3600):
        secrets = secret if secret is not None else os.environ.get(SECRET_ENV, "")
        if isinstance(secrets, (str, bytes)):
            secrets = [s for s in (secrets.split(",") if isinstance(secrets, str) else [secrets]) if s]
        if not secrets:
            raise ValueError(f"PeerConsultant needs a secret to sign resume handles (argument or {SECRET_ENV})")
        self.transport = transport
        self._secrets = [s.encode() if isinstance(s, str) else s for s in secrets]
        self.handle_ttl_s = handle_ttl_s

    async def consult(self, peer: str, question: str, *, metadata: dict | None = None, resume: dict | None = None,
                      answer: Any = None) -> dict:
        """Ask `peer`, or, with `resume` and `answer`, send it the user's answer.

        The transport call runs in a worker thread: the MCP server keeps serving while the peer works, which
        matters because the peer may call the same server meanwhile (ask_user, its own consults).
        """
        return await asyncio.to_thread(self.consult_sync, peer, question, metadata=metadata, resume=resume,
                                       answer=answer)

    def consult_sync(self, peer: str, question: str, *, metadata: dict | None = None, resume: dict | None = None,
                     answer: Any = None) -> dict:
        """consult() without the worker thread, for callers that are not async."""
        if resume is not None:
            return self._resume(peer, resume, answer)
        session_id = str(uuid.uuid4())  # 36 characters; AgentCore needs at least 33
        request = _a2a_request([{"kind": "text", "text": question}], metadata)
        reply = _reply(peer, self.transport.send(peer, request, session_id))
        return self._result(peer, reply, session_id, metadata)

    def answer_result(self, peer: str, text: str, result: dict) -> dict:
        """The tool result once `peer` has answered. Override to add more from the A2A result (e.g. metrics)."""
        return {"agent": peer, "answer": text}

    # -- internals --------------------------------------------------------------------------------------------
    def _resume(self, peer: str, resume: dict, answer: Any) -> dict:
        handle = self._verify(peer, resume)
        if answer is None:
            raise ValueError("resume needs the user's answer")
        declined = list(handle.get("declined") or [])
        if is_declined(answer) and handle.get("question"):
            declined.append(handle["question"])
        part = {"kind": "data", "data": {"interruptResponse": {"interruptId": handle["interrupt_id"],
                                                               "response": answer}}}
        request = _a2a_request([part], handle["metadata"], handle["context_id"], handle["task_id"])
        try:
            reply = _reply(peer, self.transport.send(peer, request, handle["session_id"]))
        except PeerError as exc:
            raise QuestionExpired(f"The question from {peer} could not be answered any more ({exc}). "
                                  "Ask the user to start again.") from exc
        return self._result(peer, reply, handle["session_id"], handle["metadata"], declined)

    def _result(self, peer: str, reply: dict, session_id: str, metadata: dict | None,
                declined: list[str] | None = None) -> dict:
        if "waiting" not in reply:
            result = self.answer_result(peer, reply["text"], reply["result"])
            return {**result, "declined": declined, "note": DECLINED_NOTE} if declined else result
        handle = {"v": HANDLE_VERSION, "peer": peer, "session_id": session_id, "context_id": reply["context_id"],
                  "task_id": reply["task_id"], "interrupt_id": reply["waiting"], "metadata": metadata,
                  "question": reply["question"], "declined": declined or [],
                  "exp": int(time.time()) + self.handle_ttl_s}
        return input_required(reply["question"], reply["options"], asked_by=reply["asked_by"] or [peer],
                              resume={**handle, "sig": self._sign(handle, self._secrets[0])}, agent=peer)

    @staticmethod
    def _sign(handle: dict, secret: bytes) -> str:
        body = json.dumps(handle, sort_keys=True, separators=(",", ":")).encode()
        return hmac.new(secret, body, hashlib.sha256).hexdigest()

    def _verify(self, peer: str, resume: dict) -> dict:
        if not isinstance(resume, dict) or not isinstance(resume.get("sig"), str):
            raise ResumeRejected("This answer has no valid resume handle; ask the question again.")
        handle = {k: v for k, v in resume.items() if k != "sig"}
        if not any(hmac.compare_digest(self._sign(handle, s), resume["sig"]) for s in self._secrets):
            raise ResumeRejected("This answer's resume handle was not issued here; ask the question again.")
        if handle.get("v") != HANDLE_VERSION or handle.get("peer") != peer:
            raise ResumeRejected(f"This answer belongs to a question from another agent, not {peer}.")
        if handle.get("exp", 0) < time.time():
            raise ResumeRejected(f"The question from {peer} expired; ask the user to start again.")
        return handle


def _a2a_request(parts: list[dict], metadata: dict | None, context_id: str | None = None,
                 task_id: str | None = None) -> dict:
    message: dict = {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()), "parts": parts}
    if metadata:
        message["metadata"] = metadata
    if context_id:  # continuing a task that waits for input
        message["contextId"] = context_id
        message["taskId"] = task_id
    return {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send", "params": {"message": message}}


def _reply(peer: str, response: dict) -> dict:
    """What the peer replied: {"text", "result"}, or {"waiting": interrupt id, "question", ...} while it waits for
    the user. Of several open questions only the first is passed on; the peer asks the others again."""
    if "error" in response:
        error = response["error"] or {}
        raise PeerError(f"{peer} returned an error: {error.get('message', error)}")
    result = response.get("result") or {}
    status = result.get("status") or {}
    state = status.get("state")
    if state in ("failed", "rejected", "canceled"):
        raise PeerError(f"{peer} could not answer (task {state})")
    if state == "input-required":
        parts = (status.get("message") or {}).get("parts") or []
        pending = [i for p in parts if p.get("kind") == "data" for i in (p.get("data") or {}).get("interrupts") or []]
        if not pending:
            raise PeerError(f"{peer} is waiting for input but did not say which")
        reason = pending[0].get("reason") if isinstance(pending[0].get("reason"), dict) else {}
        text = "".join(p.get("text", "") for p in parts if p.get("kind") == "text")
        return {"waiting": pending[0]["interruptId"], "question": reason.get("question") or text,
                "options": reason.get("options") or [], "asked_by": reason.get("asked_by") or [],
                "context_id": result.get("contextId"), "task_id": result.get("id")}
    parts = [p for a in result.get("artifacts") or [] for p in a.get("parts") or []] or result.get("parts") or []
    return {"text": "".join(p.get("text", "") for p in parts if p.get("kind") == "text"), "result": result}
