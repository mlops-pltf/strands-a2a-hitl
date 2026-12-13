"""Shared settings for the chain example: where each server listens, and which model the agents use."""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOST = "127.0.0.1"
_BASE = int(os.environ.get("EXAMPLE_PORT_BASE", "9100"))  # another base runs a second copy alongside
PORTS = {"mcp_server": _BASE, "planner": _BASE + 1, "booker": _BASE + 2, "state_checker": _BASE + 3}
MCP_URL = f"http://{HOST}:{PORTS['mcp_server']}/mcp"
AGENT_URLS = {name: f"http://{HOST}:{port}/" for name, port in PORTS.items() if name != "mcp_server"}


def load_env(path: Path = HERE / ".env") -> None:
    """KEY=VALUE lines from .env (e.g. runpod-llm's output) into os.environ; variables already set win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def make_model(agent_name: str):
    """The pod's OpenAI-compatible model, or a scripted one with EXAMPLE_MODEL=scripted (no pod needed)."""
    if os.environ.get("EXAMPLE_MODEL") == "scripted":
        from scripted import scripted_model

        return scripted_model(agent_name)
    from strands.models.openai import OpenAIModel

    load_env()
    return OpenAIModel(
        client_args={"base_url": os.environ["OPENAI_BASE_URL"], "api_key": os.environ["OPENAI_API_KEY"]},
        model_id=os.environ["OPENAI_MODEL"],
        params={"temperature": float(os.environ.get("EXAMPLE_TEMPERATURE", "0.2")), "max_tokens": 2048,
                # Qwen3 on vLLM thinks before every reply by default: several seconds per call, for simple choices.
                **({} if os.environ.get("EXAMPLE_THINKING") else
                   {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}})},
    )
