"""Test server: an MCP server (mcp 2.x MCPServer) with ask_user, and ask_agent consulting A2A peers.

    python tests/serve_mcp.py PORT PEERS_JSON          # PEERS_JSON: {"booker": "http://127.0.0.1:9001/"}
"""
import asyncio
import json
import sys
from typing import Any

from mcp.server import MCPServer

from strands_a2a_hitl.mcp import HttpTransport, PeerConsultant, add_ask_user

port, peers = int(sys.argv[1]), json.loads(sys.argv[2])
server = MCPServer("test-tools")
add_ask_user(server)
consultant = PeerConsultant(HttpTransport(peers), secret="test-secret")


@server.tool()
async def ask_agent(agent: str, question: str, resume: dict | None = None, answer: Any = None) -> dict:
    """Ask another agent a question and get its answer.

    Args:
        agent: The agent's name.
        question: A complete, self-contained question.
        resume: Leave empty.
        answer: Leave empty.
    """
    return await consultant.consult(agent, question, resume=resume, answer=answer)


asyncio.run(server.run_streamable_http_async(host="127.0.0.1", port=port))
