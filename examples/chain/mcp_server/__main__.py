"""Start the MCP server (mcp 2.x) with ask_user, ask_agent, check_rooms and book_room."""
import asyncio

from config import HOST, PORTS
from mcp.server import MCPServer

from mcp_server.peers import ask_agent
from mcp_server.rooms import book_room, check_rooms
from strands_a2a_hitl.mcp import add_ask_user

server = MCPServer("chain-tools")
add_ask_user(server)
for tool in (ask_agent, check_rooms, book_room):
    server.tool()(tool)

asyncio.run(server.run_streamable_http_async(host=HOST, port=PORTS["mcp_server"]))
