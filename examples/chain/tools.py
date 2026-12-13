"""The MCP server all three agents use (mcp 2.x): ask_user, ask_agent, and two pretend room tools.

    python tools.py

Each agent loads only the tools it needs (tool_filters in agents.py).
"""
import asyncio
import os
import secrets
from typing import Any

from common import HOST, PEERS, PORTS
from mcp.server import MCPServer

from strands_a2a_hitl.mcp import HttpTransport, PeerConsultant, add_ask_user

server = MCPServer("chain-tools")
add_ask_user(server)
consultant = PeerConsultant(HttpTransport(PEERS, timeout_s=600),
                            secret=os.environ.get("STRANDS_A2A_HITL_SECRET") or secrets.token_hex(32))

FREE_ROOMS = {"north": ["small", "large"], "south": ["medium"]}  # pretend data: the same every day


@server.tool()
async def ask_agent(agent: str, question: str, resume: dict | None = None, answer: Any = None) -> dict:
    """Ask another agent a question and get its answer. The other agent may ask the user something first.

    Args:
        agent: The agent's name.
        question: A complete, self-contained question or request, with every detail the agent needs.
        resume: Leave empty.
        answer: Leave empty.
    """
    return await consultant.consult(agent, question, resume=resume, answer=answer)


@server.tool()
def check_rooms(date: str, building: str) -> dict:
    """Which meeting rooms are free in a building on a date.

    Args:
        date: The date, e.g. "Friday" or "2026-12-18".
        building: "North" or "South".
    """
    rooms = FREE_ROOMS.get(building.strip().lower())
    if rooms is None:
        return {"error": f"There is no building called {building!r}; the buildings are North and South."}
    return {"date": date, "building": building, "free_rooms": rooms}


@server.tool()
def book_room(date: str, building: str, size: str) -> dict:
    """Book a meeting room (pretend: nothing is really booked).

    Args:
        date: The date, e.g. "Friday".
        building: "North" or "South".
        size: "small", "medium" or "large".
    """
    if size.strip().lower() not in FREE_ROOMS.get(building.strip().lower(), []):
        return {"booked": False, "reason": f"No free {size} room in {building} on {date}."}
    return {"booked": True, "date": date, "building": building, "size": size, "reference": f"BK-{date[:3].upper()}-1"}


asyncio.run(server.run_streamable_http_async(host=HOST, port=PORTS["tools"]))
