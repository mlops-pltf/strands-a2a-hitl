# Clients and UIs

`strands_a2a_hitl.client` is for whatever talks A2A to the agent the user talks to: a chat UI, a script, a test. It
has no dependencies and works on A2A JSON as it is on the wire (camelCase).

```python
from strands_a2a_hitl.client import answer_message, questions

response = send(user_message("Book a room"))
while open_questions := questions(response):
    q = open_questions[0]
    response = send(answer_message(q, input(f"{q.asked_by[0]} asks: {q.text} ")))   # or skip=True
```

## `questions(result)`

```python
def questions(result: dict) -> list[Question]
```

The open questions in an A2A result: a whole JSON-RPC response, a `Task`, or a `status-update` event. Empty unless
the task is `input-required`.

```python
@dataclass(frozen=True)
class Question:
    interrupt_id: str
    text: str
    task_id: str
    context_id: str
    options: list[str]
    asked_by: list[str]   # the asking agent first, then each agent that passed it on
```

## `answer_message(question, answer=None, *, skip=False)`

```python
def answer_message(question: Question, answer: Any = None, *, skip: bool = False) -> dict
```

The A2A `Message` that answers `question`: one data part
`{"interruptResponse": {"interruptId", "response"}}`, on the same `contextId` and `taskId`. With `skip=True` the
response is `{"declined": true}`. Send it with `message/send` or `message/stream`.

## Building a UI

- **One question at a time.** If several questions are open (e.g. two consulted agents both asked), answer the first;
  the agent asks the others again. You may also show all of them and answer each.
- **Show who asks.** `asked_by[0]` is the agent that needs the answer; the rest is the path it took. The text part of
  the status message already reads `"booker (via planner) asks: ..."`, for UIs that only show text.
- **Options as buttons**, and free text when there are none.
- **Offer Skip.** A paused task rejects ordinary messages, so the user can't change the subject while a question is
  open. Skip answers with a decline and lets the agent carry on.
- **Expired questions.** If a consulted agent's paused task is gone (e.g. its session ended), the consult fails with
  `QuestionExpired`. Whether the agent sees that message depends on the MCP server: the MCP SDK's `MCPServer`
  passes on only `ToolError` text and logs the rest, so the model gets "Error executing tool ask_agent". Have
  ask_agent's description say what to do then (e.g. "tell the user to try again"). If that agent's own task is gone, the A2A call itself returns an error: show it, and start a new task.

## Without the helper

Any A2A client can do the same:

1. A response whose `status.state` is `input-required` has, in `status.message.parts`, a data part with
   `interrupts`: `[{"interruptId", "name", "reason": {"question", "options", "asked_by"}}]`.
2. Answer with a message on the same `contextId` and `taskId` whose parts are only
   `{"kind": "data", "data": {"interruptResponse": {"interruptId": "...", "response": "Friday"}}}`.
