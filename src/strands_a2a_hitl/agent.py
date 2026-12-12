"""For Strands agents: tools that can pause the agent until the user answers, and serving it over A2A.

A tool asks by returning an input request (contract.input_required). PausableTool pauses the agent (a Strands
interrupt); served with PausableA2AExecutor, the A2A task becomes input-required with the question. The answer
resumes the agent, and the tool is called again with it.

Uses Strands internals (strands.types._events, StrandsA2AExecutor._stream_agent and _handle_interrupt_result);
each release is tested against the Strands versions it supports.
"""
import copy
import threading
from collections.abc import Iterable, Sequence
from typing import Any

from a2a.types import DataPart, Part, TextPart
from strands.interrupt import InterruptException
from strands.multiagent.a2a import A2AServer
from strands.multiagent.a2a.executor import INTERRUPTS_KEY, StrandsA2AExecutor
from strands.tools.mcp import MCPClient
from strands.tools.tool_provider import ToolProvider
from strands.types._events import ToolInterruptEvent, ToolResultEvent
from strands.types.tools import AgentTool, ToolContext

from .contract import INPUT_TYPE, input_request

WRAPPER_FIELDS = ("resume", "answer")  # tool arguments only PausableTool sets; hidden from the model
PAUSED_KEY = "strands_a2a_hitl.paused"  # agent.state: toolUseId -> {"round", "result"} while waiting


class PausableTool(AgentTool):
    """Wraps a tool so it can pause the agent until the user answers.

    - `resume` and `answer` are hidden from the model and removed from its input: only the user answers.
    - On resume Strands runs the tool again from the top, so the last result and its round number are kept in
      agent.state: a call is never repeated, and each round has its own interrupt name (input:0, input:1, ...).
    - The interrupt reason is the request's question and options, and its asked_by with this agent's name added.
    """

    def __init__(self, inner: AgentTool):
        super().__init__()
        self.inner = inner
        self._spec = copy.deepcopy(inner.tool_spec)
        schema = self._spec.get("inputSchema", {}).get("json", {})
        for name in WRAPPER_FIELDS:
            schema.get("properties", {}).pop(name, None)
        if "required" in schema:
            schema["required"] = [name for name in schema["required"] if name not in WRAPPER_FIELDS]

    @property
    def tool_name(self) -> str:
        return self.inner.tool_name

    @property
    def tool_spec(self):
        return self._spec

    @property
    def tool_type(self) -> str:
        return self.inner.tool_type

    async def stream(self, tool_use, invocation_state, **kwargs):
        agent = invocation_state["agent"]
        context = ToolContext(tool_use=tool_use, agent=agent, invocation_state=invocation_state,
                              cancel_signal=getattr(agent, "cancel_signal", threading.Event()))
        use_id = tool_use["toolUseId"]
        args = {k: v for k, v in (tool_use.get("input") or {}).items() if k not in WRAPPER_FIELDS}
        paused = agent.state.get(PAUSED_KEY) or {}
        if use_id in paused:  # resuming: the call that asked is already made
            round_, result = paused[use_id]["round"], paused[use_id]["result"]
        else:
            round_, result = 0, await self._call(tool_use, args, invocation_state, **kwargs)

        while request := input_request(result):
            reason = {
                "type": INPUT_TYPE,
                "question": request.get("question", ""),
                "options": request.get("options") or [],
                "asked_by": [*(request.get("asked_by") or []), agent.name],
            }
            try:
                answer = context.interrupt(f"input:{round_}", reason=reason)
            except InterruptException as exc:  # no answer yet: pause the agent
                paused[use_id] = {"round": round_, "result": result}
                agent.state.set(PAUSED_KEY, paused)
                yield ToolInterruptEvent(tool_use, [exc.interrupt])
                return
            extra = {"answer": answer, **({"resume": request["resume"]} if "resume" in request else {})}
            result = await self._call(tool_use, {**args, **extra}, invocation_state, **kwargs)
            round_ += 1

        if paused.pop(use_id, None) is not None:
            agent.state.set(PAUSED_KEY, paused)
        yield ToolResultEvent(result)

    async def _call(self, tool_use, args: dict, invocation_state: dict, **kwargs) -> dict | None:
        result = None
        async for event in self.inner.stream({**tool_use, "input": args}, invocation_state, **kwargs):
            if isinstance(event, ToolResultEvent):
                result = event["tool_result"]
        return result


class PausableToolProvider(ToolProvider):
    """Wraps a tool provider (e.g. an MCPClient) so the tools it loads are PausableTools."""

    def __init__(self, inner: ToolProvider):
        self.inner = inner

    async def load_tools(self, **kwargs: Any) -> Sequence[AgentTool]:
        return [PausableTool(tool) for tool in await self.inner.load_tools(**kwargs)]

    def add_consumer(self, consumer_id: Any, **kwargs: Any) -> None:
        self.inner.add_consumer(consumer_id, **kwargs)

    def remove_consumer(self, consumer_id: Any, **kwargs: Any) -> None:
        self.inner.remove_consumer(consumer_id, **kwargs)


class PausableMCPClient(MCPClient):
    """MCPClient whose tools are PausableTools. Same arguments as MCPClient."""

    async def load_tools(self, **kwargs: Any) -> Sequence[AgentTool]:
        return [PausableTool(tool) for tool in await super().load_tools(**kwargs)]


def pausable(tools: Iterable[Any]) -> list[Any]:
    """Wrap tools and tool providers so any of them can pause the agent; anything else is passed through."""
    wrapped = []
    for tool in tools:
        if isinstance(tool, (PausableTool, PausableToolProvider, PausableMCPClient)):
            wrapped.append(tool)
        elif isinstance(tool, ToolProvider):
            wrapped.append(PausableToolProvider(tool))
        elif isinstance(tool, AgentTool):
            wrapped.append(PausableTool(tool))
        else:
            wrapped.append(tool)
    return wrapped


class PausableA2AExecutor(StrandsA2AExecutor):
    """StrandsA2AExecutor that presents pauses well. Same arguments.

    - A pause becomes A2A input-required: the question as text (question_text) and Strands' data part with the
      open interrupts, which a client answers with an interruptResponse (see client.answer_message).
    - The task's text artifact has a fixed id and is replaced each turn, so a task that paused and resumed holds the
      last turn's answer only, not what the model wrote before it asked.
    """

    async def _stream_agent(self, agent, prompt, invocation_state, updater, stream_state):
        if stream_state is not None:  # A2A-compliant streaming: one text artifact per task, replaced each turn
            stream_state.artifact_id = f"{updater.task_id}-response"
        await super()._stream_agent(agent, prompt, invocation_state, updater, stream_state)

    async def _handle_interrupt_result(self, result, updater):
        pending, texts = [], []
        for interrupt in result.interrupts or []:
            reason = interrupt.reason if isinstance(interrupt.reason, dict) else {"question": str(interrupt.reason)}
            pending.append({"interruptId": interrupt.id, "name": interrupt.name, "reason": reason})
            texts.append(self.question_text(reason))
        await self.on_pause(result, updater)
        parts = [Part(root=TextPart(text="\n\n".join(texts) or "The agent needs more input to continue."))]
        if pending:
            parts.append(Part(root=DataPart(data={INTERRUPTS_KEY: pending})))
        await updater.requires_input(message=updater.new_agent_message(parts=parts))

    def question_text(self, reason: dict) -> str:
        """How a question reads: "booker (via planner) asks: Which date?" plus its options.

        The last agent in asked_by serves the user, so it is left out.
        """
        path = reason.get("asked_by") or []
        who = path[0] if path else "The agent"
        if len(path) > 2:
            who += f" (via {', '.join(path[1:-1])})"
        text = f"{who} asks: {reason.get('question', '')}"
        if reason.get("options"):
            text += "\nOptions: " + " | ".join(str(option) for option in reason["options"])
        return text

    async def on_pause(self, result, updater) -> None:
        """Called when the agent pauses, before the task becomes input-required. Override to add, e.g., progress
        events or metrics."""


class PausableA2AServer(A2AServer):
    """A2AServer that serves with PausableA2AExecutor. Same arguments as A2AServer.

    Set ``executor_class`` in a subclass to serve with your own PausableA2AExecutor subclass."""

    executor_class: type[PausableA2AExecutor] = PausableA2AExecutor

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        stock = self.request_handler.agent_executor
        factory = getattr(stock, "_agent_factory", None)
        self.request_handler.agent_executor = self.executor_class(
            None if factory else stock.agent,
            agent_factory=factory,
            enable_a2a_compliant_streaming=stock.enable_a2a_compliant_streaming,
            max_contexts=stock._max_contexts,
        )
