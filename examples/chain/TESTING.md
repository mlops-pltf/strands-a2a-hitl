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
