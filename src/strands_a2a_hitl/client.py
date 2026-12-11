"""For whatever talks A2A to an agent (a chat UI, a script, a test): read its questions, build the answer.

Works on A2A JSON as it is on the wire (camelCase). A Strands agent that waits for the user is in state
input-required, with its open questions in a status data part {"interrupts": [{"interruptId", "name", "reason"}]}.
Answer one at a time: the agent asks any others again.
"""
import uuid
from dataclasses import dataclass, field
from typing import Any

from .contract import DECLINED

INTERRUPTS_KEY = "interrupts"  # Strands' status data part listing open interrupts


@dataclass(frozen=True)
class Question:
    interrupt_id: str
    text: str
    task_id: str
    context_id: str
    options: list[str] = field(default_factory=list)
    asked_by: list[str] = field(default_factory=list)  # the asking agent first, then each that passed it on


def questions(result: dict) -> list[Question]:
    """Open questions in an A2A result (a Task, a status-update, or a whole JSON-RPC response); [] if none."""
    if "jsonrpc" in result:
        result = result.get("result") or {}
    status = result.get("status") or {}
    if status.get("state") != "input-required":
        return []
    task_id = result.get("id") if result.get("kind", "task") == "task" else result.get("taskId")
    found = []
    for part in (status.get("message") or {}).get("parts") or []:
        data = part.get("data") if part.get("kind") == "data" else None
        for interrupt in (data or {}).get(INTERRUPTS_KEY) or []:
            reason = interrupt.get("reason") if isinstance(interrupt.get("reason"), dict) else {}
            found.append(Question(
                interrupt_id=interrupt["interruptId"],
                text=str(reason.get("question") or ""),
                task_id=task_id or result.get("taskId") or "",
                context_id=result.get("contextId") or "",
                options=[str(option) for option in reason.get("options") or []],
                asked_by=[str(name) for name in reason.get("asked_by") or []],
            ))
    return found


def answer_message(question: Question, answer: Any = None, *, skip: bool = False) -> dict:
    """The A2A Message that answers `question`: an interruptResponse on the same context and task."""
    if not skip and answer is None:
        raise ValueError("give an answer, or skip=True")
    response = DECLINED if skip else answer
    return {
        "kind": "message",
        "role": "user",
        "messageId": str(uuid.uuid4()),
        "contextId": question.context_id,
        "taskId": question.task_id,
        "parts": [{"kind": "data", "data": {
            "interruptResponse": {"interruptId": question.interrupt_id, "response": response}}}],
    }
