"""Test server: a scripted Strands agent served with PausableA2AServer, tools from an MCP server.

    python tests/serve_peer.py NAME PORT MCP_URL TURNS_JSON

Each new A2A conversation gets a fresh agent replaying TURNS_JSON (helpers.ScriptedModel).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from helpers import ScriptedModel  # noqa: E402
from strands import Agent  # noqa: E402
from strands.tools.mcp import MCPClient  # noqa: E402

from strands_a2a_hitl.agent import PausableA2AServer, pausable  # noqa: E402

name, port, mcp_url, turns = sys.argv[1], int(sys.argv[2]), sys.argv[3], json.loads(sys.argv[4])


def make_agent(_context_id):
    return Agent(name=name, description=f"test peer {name}", model=ScriptedModel(turns),
                 tools=pausable([MCPClient(url=mcp_url)]), callback_handler=None)


PausableA2AServer(agent_factory=make_agent, host="127.0.0.1", port=port,
                  enable_a2a_compliant_streaming=True).serve(host="127.0.0.1", port=port)
