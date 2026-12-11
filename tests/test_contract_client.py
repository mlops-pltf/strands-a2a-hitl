import json

import pytest

from strands_a2a_hitl.client import Question, answer_message, questions
from strands_a2a_hitl.contract import (
    DECLINED,
    INPUT_TYPE,
    answered,
    declined,
    input_request,
    input_required,
    is_declined,
)


def test_shapes():
    assert input_required("Which date?") == {"type": INPUT_TYPE, "status": "input_required",
                                            "question": "Which date?", "options": []}
    full = input_required("Size?", ["s", "l"], asked_by=["booker"], resume={"x": 1}, agent="booker")
    assert (full["options"], full["asked_by"], full["resume"], full["agent"]) == (["s", "l"], ["booker"], {"x": 1},
                                                                                 "booker")
    assert answered("Friday") == {"type": INPUT_TYPE, "status": "answered", "answer": "Friday"}
    assert declined()["status"] == "declined"
    assert is_declined(DECLINED) and not is_declined("Friday") and not is_declined({"declined": "yes"})


@pytest.mark.parametrize("result", [
    {"status": "success", "content": [{"text": json.dumps(input_required("q"))}]},
    {"status": "success", "content": [], "structuredContent": input_required("q")},
    {"status": "success", "content": [], "structuredContent": {"result": input_required("q")}},
])
def test_input_request_found(result):
    assert input_request(result)["question"] == "q"


@pytest.mark.parametrize("result", [
    None,
    {"status": "error", "content": [{"text": json.dumps(input_required("q"))}]},
    {"status": "success", "content": [{"text": "not json"}]},
    {"status": "success", "content": [{"text": json.dumps(answered("x"))}]},
    {"status": "success", "content": [{"text": json.dumps({"type": "other", "status": "input_required"})}]},
])
def test_input_request_not_found(result):
    assert input_request(result) is None


TASK = {
    "kind": "task", "id": "t1", "contextId": "c1",
    "status": {"state": "input-required", "message": {"kind": "message", "role": "agent", "messageId": "m", "parts": [
        {"kind": "text", "text": "booker (via planner) asks: Which date?"},
        {"kind": "data", "data": {"interrupts": [
            {"interruptId": "i1", "name": "input:0",
             "reason": {"question": "Which date?", "options": ["Fri"], "asked_by": ["booker", "planner"]}},
        ]}},
    ]}},
}


def test_questions_from_a_task_and_a_response():
    expected = [Question("i1", "Which date?", "t1", "c1", ["Fri"], ["booker", "planner"])]
    assert questions(TASK) == expected
    assert questions({"jsonrpc": "2.0", "id": "1", "result": TASK}) == expected
    update = {**TASK, "kind": "status-update", "taskId": "t1"}
    del update["id"]
    assert questions(update) == expected
    assert questions({**TASK, "status": {"state": "completed"}}) == []


def test_answer_message():
    [question] = questions(TASK)
    message = answer_message(question, "Friday")
    assert (message["contextId"], message["taskId"]) == ("c1", "t1")
    assert message["parts"] == [{"kind": "data", "data": {"interruptResponse": {"interruptId": "i1",
                                                                                "response": "Friday"}}}]
    skipped = answer_message(question, skip=True)
    assert skipped["parts"][0]["data"]["interruptResponse"]["response"] == DECLINED
    with pytest.raises(ValueError):
        answer_message(question)
