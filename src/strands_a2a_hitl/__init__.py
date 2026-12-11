"""Human-in-the-loop for chains of Strands agents over A2A.

  contract   the wire format of questions and answers; no dependencies
  client     for UIs and callers: read an agent's questions, build the answer
  mcp        for MCP servers: the ask_user tool, consulting agents that may ask (PeerConsultant)
  agent      for Strands agents: tools that can pause the agent, serving it over A2A   (extra: strands)
  agentcore  a PeerConsultant transport for AgentCore Runtime                         (extra: agentcore)
"""

__version__ = "0.1.0.dev0"
