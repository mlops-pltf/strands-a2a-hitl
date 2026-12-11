"""Test helpers: a scripted model instead of a real one, and starting local servers."""
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

from strands.models.model import Model

TESTS = Path(__file__).resolve().parent


class ScriptedModel(Model):
    """Answers with the next scripted turn: ("tool", name, input[, text said first]) or ("text", text)."""

    def __init__(self, turns):
        self.turns = [list(turn) for turn in turns]
        self.calls = 0

    def update_config(self, **model_config):
        pass

    def get_config(self):
        return {}

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError
        yield

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.calls += 1
        turn = self.turns.pop(0)
        yield {"messageStart": {"role": "assistant"}}
        if turn[0] == "tool":
            if len(turn) > 3:  # what the model says before it calls the tool
                yield {"contentBlockDelta": {"delta": {"text": turn[3]}}}
                yield {"contentBlockStop": {}}
            tool_use = {"toolUseId": f"tu-{uuid.uuid4().hex[:8]}", "name": turn[1]}
            yield {"contentBlockStart": {"start": {"toolUse": tool_use}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(turn[2])}}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockDelta": {"delta": {"text": turn[1]}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for_port(port: int, seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return
        except OSError:
            time.sleep(0.1)
    raise TimeoutError(f"nothing listens on port {port}")


def start(script: str, *args: str) -> subprocess.Popen:
    """Run tests/<script> with this Python; its output goes to /dev/null unless TEST_SERVER_LOGS is set."""
    output = None if os.environ.get("TEST_SERVER_LOGS") else subprocess.DEVNULL
    return subprocess.Popen([sys.executable, str(TESTS / script), *args], stdout=output, stderr=output)


def stop(*processes: subprocess.Popen) -> None:
    for process in processes:
        process.terminate()
        process.wait(timeout=10)
