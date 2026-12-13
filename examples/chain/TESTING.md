# Live test log

Scenarios for a real model (`run.py` without `--scripted`). Each run: date, model, result, notes.

| # | Scenario | How | Expect |
|---|---|---|---|
| 1 | A question two hops down | "Book a meeting room for Friday" | state_checker asks for the building (asked_by state_checker > booker > planner); the answer reaches it |
| 2 | Options | answer by number | booker offers the free sizes; the picked one is booked |
| 3 | Skip | `/skip` the building | state_checker carries on without it (asks again or says it can't), nothing hangs |
| 4 | Two questions from one agent | "Book a room" (no date) | state_checker asks date and building in turn; each answer lands |
| 5 | The model doesn't answer itself | any question | the agent waits for the user; no made-up building or size |
| 6 | No repeated text | after a resume | planner's final reply has no text from before the question |
| 7 | Everything known up front | "Book a large room in North on Friday" | no questions at all |
| 8 | Follow-up in the same conversation | after a booking: "and one in South too" | context kept; a new chain of questions works |
| 9 | Tampered handle | (scripted, in tests) | covered by tests/test_mcp.py |
| 10 | A peer restarted while it waits | kill booker during a question, restart, answer | a clear error to the user, not a hang |

## Runs

| Date | Model | Scenarios | Result | Notes |
|---|---|---|---|---|
| 2026-12-13 | scripted | 1, 2, 3 | pass | wiring only: two-hop question with asked_by, options, skip |
| 2026-12-13 | Qwen3-32B-AWQ, vLLM, A40, thinking on | 1 (old booker prompt) | pass, but no 2-hop | booker asked the building itself; prompt fixed (state_checker asks) |
| 2026-12-13 | same | 1 | pass | 2-hop question (state_checker > booker > planner), size with options, booked; 71 s / 66 s / 22 s per step |
| 2026-12-13 | same | 3 (skip) | finding F1 | skip reached state_checker; then booker, then planner asked the same question again |
| 2026-12-13 | same | 4 | pass so far | date then building from state_checker, two questions in a row, both answers landed |

## Findings

**F1. A skipped question is asked again by every agent above (scenario 3).** The user skips state_checker's
"Which building?". state_checker gets `declined` and replies that it can't check without a building. booker only
sees that reply, so it asks the user the same question, and so does planner: three questions for one skip.
Nothing hangs, and planner ends politely. Fix options:
- library (preferred): PeerConsultant knows the user declined (it delivered the answer {"declined": true}), so
  the result it returns could say so, e.g. `{"agent", "answer", "declined": ["Which building?"]}`, plus a line
  in the ask_agent/ask_user descriptions: don't ask the user again for what they declined.
- prompts only: "if a consulted agent could not get something from the user, don't ask for it again".

**F2. Slow: 20-70 s per step with Qwen3 thinking on.** Each user turn is 6+ model calls in sequence, and each
call thinks first. `config.py` now turns thinking off (`chat_template_kwargs.enable_thinking=false`;
`EXAMPLE_THINKING=1` keeps it); to compare on the next run.

**F3. Prompt: booker asked the building itself** instead of leaving it to state_checker, so the 2-hop path
wasn't exercised. Fixed in agents/booker.py ("never ask the user for the date or building yourself").

**F4. Cosmetic: planner's final reply starts with blank lines** (Qwen3 leftovers). Strip in chat.py, or check
with thinking off.

**F5. Log noise:** every model call logs `reasoningContent is not supported in multi-turn conversations with the
Chat Completions API` (Strands OpenAIModel dropping Qwen3's reasoning from history). Harmless.

**F6. The chat waits for whole turns** (message/send). The agents serve A2A streaming already; a chat on
message/stream would show text as it comes.

## Environment notes

- runpod-llm was fixed for RunPod REST API v2 (v1 retired 2026-11-15) in its now-git repo, commit 192883f. On this
  Intel Mac it isn't installable as a uv tool (cryptography>=50 has arm64-only wheels); use
  `/Users/potter/Documents/MLArena/runpod-llm/.venv/bin/runpod-llm`.
- Pod: `--name hitl`, A40 Secure Cloud ($0.59/h). `runpod-llm stop --name hitl` after each session.
- A second copy runs alongside with `EXAMPLE_PORT_BASE=9200` (logs in logs-9200/).
- `python examples/chain/scenarios.py 1 3 4` plays scenarios without typing (scripted answers to each question,
  asked_by and seconds per step printed). Scenarios in it: 1, 3, 4, 7, 8.
