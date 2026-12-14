"""ask_agent: consult another agent. While that agent waits for the user, its question is returned instead."""
import os
import secrets
from typing import Any

from config import AGENT_URLS

from strands_a2a_hitl.mcp import HttpTransport, PeerConsultant

consultant = PeerConsultant(HttpTransport(AGENT_URLS, timeout_s=600),
                            secret=os.environ.get("STRANDS_A2A_HITL_SECRET") or secrets.token_hex(32))


async def ask_agent(agent: str, question: str, resume: dict | None = None, answer: Any = None) -> dict:
    """Ask another agent a question and get its answer. The other agent may ask the user something first.

    If this tool fails, tell the user the request didn't go through and to try again; don't ask for other details.

    Args:
        agent: The agent's name.
        question: A complete, self-contained question or request, with every detail the agent needs.
        resume: Leave empty.
        answer: Leave empty.
    """
    return await consultant.consult(agent, question, resume=resume, answer=answer)
