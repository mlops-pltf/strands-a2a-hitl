"""agent: PausableTool, pausable(), PausableA2AExecutor and PausableA2AServer, in one process."""
import asyncio
import json
import uuid

from a2a.types import Message, MessageSendParams, TextPart
from helpers import ScriptedModel
from strands import Agent, tool
from strands.tools.mcp import MCPClient
from strands.types._events import ToolResultEvent
from strands.types.tools import AgentTool

from strands_a2a_hitl.agent import (
    PAUSED_KEY,
    PausableA2AExecutor,
    PausableA2AServer,
    PausableTool,
    PausableToolProvider,
    pausable,
)
from strands_a2a_hitl.client import answer_message, questions
from strands_a2a_hitl.contract import DECLINED, answered, declined, input_required, is_declined

CALLS = []


@tool
def book_room(date: str = "", answer: str | dict | None = None) -> dict:
    """Book a room; asks for the date when it is missing.

    Args:
        date: The date.
        answer: Leave empty.
    """
    CALLS.append({"date": date, "answer": answer})
    if not date and answer is None:
        return input_required("Which date?", ["Friday", "Monday"])
    if is_declined(answer):
        return declined()
    return answered(f"Booked for {date or answer}.")


def _agent(turns, tools=None):
    return Agent(name="booker", model=ScriptedModel(turns), tools=tools or pausable([book_room]),
                 callback_handler=None)


def _respond(agent, interrupt, response):
    return agent([{"interruptResponse": {"interruptId": interrupt.id, "response": response}}])


def _last_result(agent) -> dict:
    result = [b["toolResult"] for m in agent.messages for b in m["content"] if "toolResult" in b][-1]
    return result


def test_a_local_tool_pauses_the_agent_and_gets_the_answer():
    CALLS.clear()
    agent = _agent([("tool", "book_room", {"answer": "forged by the model"}), ("text", "Done.")])
    spec = agent.tool_registry.registry["book_room"].tool_spec
    assert "answer" not in spec["inputSchema"]["json"]["properties"]

    paused = agent("book a room")
    assert paused.stop_reason == "interrupt"
    [interrupt] = paused.interrupts
    assert interrupt.name == "input:0"
    assert interrupt.reason["question"] == "Which date?"
    assert interrupt.reason["asked_by"] == ["booker"]
    assert CALLS == [{"date": "", "answer": None}]  # the model's "answer" never reached the tool

    done = _respond(agent, interrupt, "Friday")
    assert done.stop_reason == "end_turn"
    assert CALLS[-1] == {"date": "", "answer": "Friday"}
    assert len(CALLS) == 2  # the first call was not repeated on resume
    assert agent.state.get(PAUSED_KEY) == {}


def test_skip():
    agent = _agent([("tool", "book_room", {}), ("text", "Done.")])
    [interrupt] = agent("book").interrupts
    _respond(agent, interrupt, DECLINED)
    assert json.loads(_last_result(agent)["content"][0]["text"])["status"] == "declined"


class TwoQuestions(AgentTool):
    """Stands in for a consult whose peer asks twice; records each call's input."""

    tool_name = "ask_agent"
    tool_type = "python"
    tool_spec = {"name": "ask_agent", "description": "fake", "inputSchema": {"json": {
        "type": "object", "properties": {"agent": {"type": "string"}, "resume": {"type": "object"},
                                         "answer": {"type": "string"}}, "required": ["agent", "answer"]}}}

    def __init__(self):
        super().__init__()
        self.inputs = []

    async def stream(self, tool_use, invocation_state, **kwargs):
        self.inputs.append(dict(tool_use["input"]))
        n = len(self.inputs) - 1
        data = (input_required(f"question {n}", asked_by=["booker"], resume={"round": n}) if n < 2
                else {"agent": "booker", "answer": "done"})
        yield ToolResultEvent({"toolUseId": tool_use["toolUseId"], "status": "success",
                               "content": [{"text": json.dumps(data)}]})


def test_a_tool_can_ask_several_times_and_is_never_called_twice_for_one_step():
    inner = TwoQuestions()
    wrapped = PausableTool(inner)
    assert wrapped.tool_spec["inputSchema"]["json"]["required"] == ["agent"]
    model = ScriptedModel([("tool", "ask_agent", {"agent": "booker"}), ("text", "ok")])
    agent = Agent(name="planner", model=model, tools=[wrapped], callback_handler=None)

    first = agent("plan")
    assert first.interrupts[0].reason["asked_by"] == ["booker", "planner"]  # the path grows by one per hop
    second = _respond(agent, first.interrupts[0], "Friday")
    assert second.interrupts[0].name == "input:1"
    done = _respond(agent, second.interrupts[0], "large")

    assert done.stop_reason == "end_turn"
    assert inner.inputs == [{"agent": "booker"}, {"agent": "booker", "answer": "Friday", "resume": {"round": 0}},
                            {"agent": "booker", "answer": "large", "resume": {"round": 1}}]
    assert model.calls == 2  # the model never saw the questions


def test_pausable_wraps_tools_and_providers_only():
    client = MCPClient(url="http://127.0.0.1:1/mcp")
    wrapped = pausable([book_room, client, "a/module/path.py"])
    assert isinstance(wrapped[0], PausableTool)
    assert isinstance(wrapped[1], PausableToolProvider) and wrapped[1].inner is client
    assert wrapped[2] == "a/module/path.py"
    assert pausable(wrapped)[:2] == wrapped[:2]  # not wrapped twice


def test_question_text():
    text = PausableA2AExecutor(agent_factory=lambda _: None).question_text
    assert text({"question": "Which date?", "asked_by": ["booker"]}) == "booker asks: Which date?"
    assert text({"question": "Q", "asked_by": ["booker", "supervisor"]}) == "booker asks: Q"
    assert text({"question": "Q", "options": ["a", "b"], "asked_by": ["booker", "planner", "supervisor"]}) == \
        "booker (via planner) asks: Q\nOptions: a | b"


# ---------------------------------------------------------------------------
# Over A2A: PausableA2AServer's request handler, as a client sees it
# ---------------------------------------------------------------------------

def _send(handler, message: dict):
    return asyncio.run(handler.on_message_send(MessageSendParams(message=Message.model_validate(message))))


def test_served_over_a2a():
    def make_agent(_context_id):
        return _agent([("tool", "book_room", {}, "Let me check."), ("text", "Booked for Friday.")])

    server = PausableA2AServer(agent_factory=make_agent, enable_a2a_compliant_streaming=True)
    handler = server.request_handler
    assert isinstance(handler.agent_executor, PausableA2AExecutor)

    first = _send(handler, {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()),
                            "parts": [{"kind": "text", "text": "book a room"}]}).model_dump(mode="json", by_alias=True)
    [question] = questions(first)
    assert (question.text, question.options, question.asked_by) == ("Which date?", ["Friday", "Monday"], ["booker"])
    assert first["status"]["message"]["parts"][0]["text"] == "booker asks: Which date?\nOptions: Friday | Monday"

    done = _send(handler, answer_message(question, "Friday"))
    assert done.status.state.value == "completed"
    assert len(done.artifacts) == 1  # one text artifact for the whole task, replaced each turn
    text = "".join(p.root.text for p in done.artifacts[0].parts if isinstance(p.root, TextPart))
    assert text == "Booked for Friday."  # not "Let me check." from the turn before the question


def test_a2a_server_keeps_its_arguments():
    server = PausableA2AServer(agent_factory=lambda _: _agent([]), max_contexts=7)
    executor = server.request_handler.agent_executor
    assert executor._max_contexts == 7 and executor._agent_factory is not None


def test_a2a_server_with_own_executor():
    class MyExecutor(PausableA2AExecutor):
        pass

    class MyServer(PausableA2AServer):
        executor_class = MyExecutor

    executor = MyServer(agent_factory=lambda _: _agent([]), max_contexts=7).request_handler.agent_executor
    assert type(executor) is MyExecutor and executor._max_contexts == 7
