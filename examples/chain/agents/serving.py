"""What every agent here shares: tools from the MCP server, made pausable, and serving over A2A."""
from config import HOST, MCP_URL, PORTS, make_model
from strands import Agent
from strands.tools.mcp import MCPClient

from strands_a2a_hitl.agent import PausableA2AServer, pausable


def serve(name: str, *, description: str, prompt: str, tools: list[str]) -> None:
    """Serve agent `name` on its port; each A2A conversation gets a fresh agent with only `tools` loaded."""

    def make_agent(_context_id):
        mcp_tools = MCPClient(url=MCP_URL, tool_filters={"allowed": tools})
        return Agent(name=name, description=description, system_prompt=prompt, model=make_model(name),
                     tools=pausable([mcp_tools]), callback_handler=None)

    PausableA2AServer(agent_factory=make_agent, host=HOST, port=PORTS[name],
                      enable_a2a_compliant_streaming=True).serve(host=HOST, port=PORTS[name])
