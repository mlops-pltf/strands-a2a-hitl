# How it works

Three standard pieces carry the whole mechanism:

- **Strands interrupts.** A tool can pause its agent; on resume, the same interrupt returns the answer.
- **A2A `input-required`.** A Strands agent served over A2A turns an interrupt into a task waiting for input. The
  task resumes on a message with the same `contextId` and `taskId` whose only part is an `interruptResponse`.
- **An input request** returned by a tool: plain JSON, so any MCP server in any language can produce it.

This package joins them: a wrapper turns input requests into interrupts, the executor shows them well, and
`PeerConsultant` passes a consulted agent's question on to its caller as a new input request.

## A question, step by step

```mermaid
sequenceDiagram
    actor U as User
    participant P as planner
    participant M as MCP server
    participant B as booker

    U->>P: Book a room
    P->>M: ask_agent(booker, "Book a room")
    M->>B: A2A message (new session)
    B->>M: ask_user("Which date?")
    M-->>B: input_required
    B->>B: PausableTool → interrupt
    B-->>M: task input-required
    M-->>P: input_required + resume handle
    P->>P: PausableTool → interrupt
    P-->>U: task input-required: "booker asks: Which date?"
    U->>P: interruptResponse "Friday"
    P->>M: ask_agent(resume, answer "Friday")
    M->>B: interruptResponse (same session, context, task)
    B->>M: ask_user(answer "Friday")
    M-->>B: answered "Friday"
    B-->>M: Booked for Friday.
    M-->>P: {agent: booker, answer: ...}
    P-->>U: From booker: Booked for Friday.
```

1. **The asking agent's model** calls `ask_user(question, options)`. The tool returns an input request. The
   agent's `PausableTool` interrupts the agent, which parks; its A2A task becomes `input-required`.
2. **`PeerConsultant`** sees `input-required` in the consulted agent's reply and returns a new input request with
   the same question and a signed `resume` handle: which session, context, task and interrupt to answer.
3. **Each caller's `PausableTool`** gets that request and interrupts its own agent with the same question. The
   question climbs hop by hop until the agent the user talks to is `input-required`. No model sees the pause.
4. **The answer** goes down the same way. At each level the interrupt returns the answer, and the wrapper calls the
   same tool again with `resume` and `answer`: `PeerConsultant` sends an `interruptResponse` to the same session,
   context and task; at the bottom, `ask_user` returns `answered` to the asking agent's model.

## The wire format

An input request, as a tool returns it:

```json
{"type": "strands-a2a-hitl.input/v1", "status": "input_required",
 "question": "Which date?", "options": ["Friday", "Monday"], "asked_by": ["booker"], "resume": {"...": "..."}}
```

| Field | Meaning |
|---|---|
| `type` | the contract and its version; the wrapper matches on it |
| `status` | `input_required`; once answered, `answered` (with `answer`) or `declined` (with `note`) |
| `question`, `options` | what to ask, and the possible answers when there are only a few |
| `asked_by` | the path the question took: the asking agent first, then each agent that passed it on |
| `resume` | opaque to everyone but the component that issued it (`PeerConsultant`) |

The helpers in `strands_a2a_hitl.contract` build these: `input_required()`, `answered()`, `declined()`,
`is_declined()`, and `input_request(tool_result)` to find one in a Strands tool result (structured content or JSON
text). A skip is answered with `{"declined": true}` (`contract.DECLINED`).

On the A2A side, a paused task's status message carries the question as text and Strands' data part:

```json
{"interrupts": [{"interruptId": "...", "name": "input:0",
                 "reason": {"type": "strands-a2a-hitl.input/v1", "question": "Which date?", "options": [],
                            "asked_by": ["booker", "planner"]}}]}
```

## Rules that keep it correct

- **Only the user answers.** `resume` and `answer` are removed from the tool's schema and from the model's input,
  so a model cannot answer its own question or forge a resume.
- **No repeated calls.** On resume Strands runs the interrupted tool again from the top, so `PausableTool` keeps the
  last result in `agent.state` by `toolUseId` and skips the calls already made. Tools that finished in the same
  step are not re-run.
- **One name per round.** Interrupt ids derive from the `toolUseId` and the name, so names carry a round number
  (`input:0`, `input:1`): a reused name would return the previous answer, and a tool can ask several times.
- **Sticky sessions.** A consult starts a new session; its resumes reuse it, so the answer reaches the process that
  holds the paused agent. See [Deployment](deployment.md).
- **Signed handles.** A `resume` handle is HMAC-signed and expires, so a tampered, foreign or stale handle is
  rejected before anything is sent.
- **One question at a time.** If a consulted agent has several open questions, the first is passed on; Strands
  raises the others again after the answer, so they follow one by one.
- **The MCP server keeps serving.** A consult waits in a worker thread: the consulted agent may call the same server
  meanwhile (`ask_user`, its own consults).
- **Only the last turn's answer.** A task that pauses runs in several turns; its text artifact is replaced each
  turn, so the finished task doesn't repeat what the model wrote before it asked ("Let me check...").
- **Skip.** A paused task accepts only answers. A UI offers **Skip**, which answers with a decline; `ask_user`
  returns `declined` and the agent carries on without the information. The agents above learn it too: each
  `PeerConsultant` that passed the question on lists it as `declined` in the peer's answer, so none of them asks
  the user again.
