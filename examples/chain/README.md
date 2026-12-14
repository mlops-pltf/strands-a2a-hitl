# A chain of three agents, with a real model

```text
user --> planner --ask_agent--> booker --ask_agent--> state_checker
                                (book_room)           (check_rooms)
```

Every agent can ask the user with `ask_user`. A question from state_checker goes up through booker and planner
to the chat, and the answer comes back down. Each agent is a `PausableA2AServer` on its own port; one MCP server
(`mcp_server/`) has `ask_user`, `ask_agent` (a `PeerConsultant`) and two pretend room tools.

## Run it

```bash
uv pip install "strands-a2a-hitl[mcp,strands]" "strands-agents[openai]"   # in this repo: .venv already has them

python examples/chain/run.py --scripted   # scripted models: checks the wiring, no model needed
python examples/chain/run.py              # a real model from examples/chain/.env
```

`.env` holds an OpenAI-compatible endpoint, e.g. a vLLM pod from
[runpod-llm](https://runpod-llm.readthedocs.io/) (`runpod-llm up > examples/chain/.env`):

```text
OPENAI_BASE_URL=https://<pod id>-8000.proxy.runpod.net/v1
OPENAI_API_KEY=...
OPENAI_MODEL=Qwen/Qwen3-32B-AWQ
```

Try "Book a meeting room for Friday". In the chat, type a number to pick an option, `/skip` to decline a
question, `/new` for a new conversation and `/quit` to stop. Server logs are in `examples/chain/logs/`.

`python examples/chain/scenarios.py 1 3 11` plays test scenarios without typing; what they check, and what live
runs found, is in [TESTING.md](TESTING.md).

```text
agents/
  planner.py        the agent the user talks to; hands bookings to booker
  booker.py         books rooms; asks state_checker which are free
  state_checker.py  knows which rooms are free; asks the user for a missing date or building
  serving.py        what they share: MCP tools made pausable, served with PausableA2AServer
mcp_server/
  __main__.py       the MCP server: ask_user plus the tools below
  peers.py          ask_agent, a PeerConsultant
  rooms.py          check_rooms, book_room (pretend data)
config.py           ports, and the model (.env or scripted)
chat.py             the user: shows each question with its asked_by, sends the answer
run.py              starts the MCP server and the agents, then the chat
scripted.py         the scripted models for --scripted
scenarios.py        plays the scenarios in TESTING.md, answering each question from a script
```

Each server also runs on its own from this folder, e.g. `python -m mcp_server` or `python -m agents.booker`.
