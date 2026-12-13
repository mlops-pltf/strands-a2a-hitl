"""One of the three agents, served over A2A with PausableA2AServer:

    python agents.py planner | booker | state_checker

    user --> planner --ask_agent--> booker --ask_agent--> state_checker
                                   (book_room)            (check_rooms)
             every agent can ask the user with ask_user; questions go up the chain, answers come back down
"""
import sys

from common import HOST, PORTS, TOOLS_URL, make_model
from strands import Agent
from strands.tools.mcp import MCPClient

from strands_a2a_hitl.agent import PausableA2AServer, pausable

AGENTS = {
    "planner": {
        "description": "Talks to the user and plans their office tasks; hands room bookings to booker.",
        "tools": ["ask_agent", "ask_user"],
        "prompt": "You are planner, the assistant the user talks to. For any meeting-room booking, call ask_agent "
                  "with agent=\"booker\" and pass on everything the user told you. Do not ask the user for details "
                  "booker can ask for itself. Report booker's result to the user in one or two sentences.",
    },
    "booker": {
        "description": "Books meeting rooms; checks availability with state_checker first.",
        "tools": ["ask_agent", "ask_user", "book_room"],
        "prompt": "You are booker; you book meeting rooms. First call ask_agent with agent=\"state_checker\" to find "
                  "which rooms are free on the date (pass on the building if you know it). If more than one room "
                  "size is free and the request does not say which, ask the user with ask_user, offering the free "
                  "sizes as options. Then call book_room and reply with the booking reference.",
    },
    "state_checker": {
        "description": "Knows which meeting rooms are free, per building and date.",
        "tools": ["ask_user", "check_rooms"],
        "prompt": "You are state_checker; you report which meeting rooms are free. You need a date and a building "
                  "(North or South). If either is missing from the request, ask the user with ask_user, offering "
                  "the buildings as options. Then call check_rooms and reply with the free room sizes.",
    },
}

name = sys.argv[1]
spec = AGENTS[name]


def make_agent(_context_id):
    """A fresh agent for each A2A conversation."""
    tools = MCPClient(url=TOOLS_URL, tool_filters={"allowed": spec["tools"]})
    return Agent(name=name, description=spec["description"], system_prompt=spec["prompt"],
                 model=make_model(name), tools=pausable([tools]), callback_handler=None)


PausableA2AServer(agent_factory=make_agent, host=HOST, port=PORTS[name],
                  enable_a2a_compliant_streaming=True).serve(host=HOST, port=PORTS[name])
