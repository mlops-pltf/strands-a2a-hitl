"""The wire format of questions and answers. No dependencies, so any MCP server can produce it.

A tool asks the user by returning an input request; once called again with the user's answer, it returns
`answered` (or `declined` when the user skipped):

    {"type": "strands-a2a-hitl.input/v1", "status": "input_required", "question": "Which date?",
     "options": ["Friday", "Monday"], "asked_by": ["booker"], "resume": {...}}

`asked_by` is the path the question took: the asking agent first, then each agent that passed it on.
`resume` is opaque to everyone but the component that issued it (PeerConsultant).
"""
import json
from typing import Any

INPUT_TYPE = "strands-a2a-hitl.input/v1"
DECLINED = {"declined": True}  # the answer when the user skips a question


def input_required(question: str, options: list[str] | None = None, *, asked_by: list[str] | None = None,
                   resume: dict | None = None, **extra: Any) -> dict:
    """Ask the user `question`, optionally offering `options`."""
    request = {"type": INPUT_TYPE, "status": "input_required", "question": question, "options": list(options or [])}
    if asked_by:
        request["asked_by"] = list(asked_by)
    if resume is not None:
        request["resume"] = resume
    return {**request, **extra}


def answered(answer: Any) -> dict:
    """The user answered."""
    return {"type": INPUT_TYPE, "status": "answered", "answer": answer}


def declined(note: str = "The user chose not to answer. Carry on without this information; don't guess it or "
                         "choose for the user. If you can't finish without it, say what is missing.") -> dict:
    """The user skipped the question."""
    return {"type": INPUT_TYPE, "status": "declined", "note": note}


def is_declined(answer: Any) -> bool:
    """Whether `answer` is a skip ({"declined": true})."""
    return isinstance(answer, dict) and answer.get("declined") is True


def input_request(tool_result: dict | None) -> dict | None:
    """The input request in a Strands tool result, or None.

    MCP tools return it as structured content (as-is, or under "result") or as JSON text.
    """
    if not tool_result or tool_result.get("status") == "error":
        return None
    candidates = []
    structured = tool_result.get("structuredContent")
    if isinstance(structured, dict):
        candidates += [structured, structured.get("result")]
    for content in tool_result.get("content") or []:
        if isinstance(content, dict) and isinstance(content.get("text"), str):
            try:
                candidates.append(json.loads(content["text"]))
            except ValueError:
                continue
    for data in candidates:
        if isinstance(data, dict) and data.get("type") == INPUT_TYPE and data.get("status") == "input_required":
            return data
    return None
