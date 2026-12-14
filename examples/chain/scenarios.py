"""Play TESTING.md's scenarios without typing: python examples/chain/scenarios.py [numbers...]

Starts the MCP server and agents (like run.py), then plays each scenario: a list of user turns; each question
from the chain is answered from `answers` (the first key found in the question or its options, else /skip).
Prints each question with its asked_by, the seconds each step took, and planner's reply.
"""
import os
import secrets
import subprocess
import sys
import time
import uuid

import chat
from config import HERE, PORTS
from run import wait_for

from strands_a2a_hitl.client import answer_message, questions

SKIP = "/skip"
SCENARIOS = {
    1: (["Book a meeting room for Friday"], {"building": "1", "size": "large"}),
    3: (["Book a meeting room for Friday"], {"building": SKIP, "size": "1"}),
    4: (["Book a meeting room"], {"date": "Friday", "building": "North", "size": "small"}),
    7: (["Book a large room in the North building on Friday"], {}),
    8: (["Book a small room in North on Friday", "and one in South too, same day"], {"size": "medium"}),
    11: (["Book a meeting room for Friday"], {"building": "North", "small": "!purple"}),  # F7: a wrong answer
    12: (["Book a meeting room for Friday"], {"building": "North", "small": SKIP}),  # F7: a skipped choice
}


def pick(question, answers):
    """The first answer whose key is in the question or its options and that fits them (an option, a number, /skip).

    A value starting with "!" is sent as it is, fitting or not."""
    options = [o.lower() for o in question.options]
    for key, value in answers.items():
        fits = not options or value == SKIP or value.isdigit() or value.lower() in options or value.startswith("!")
        if key in " ".join([question.text.lower(), *options]) and fits:
            return value.removeprefix("!")
    return answers.get("default", SKIP)


def play(number):
    turns, answers = SCENARIOS[number]
    print(f"\n===== scenario {number} =====", flush=True)
    context_id = None
    for text in turns:
        print(f"you> {text}", flush=True)
        message = {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()),
                   "parts": [{"kind": "text", "text": text}]}
        if context_id:
            message["contextId"] = context_id
        t0 = time.monotonic()
        response = chat.send(message)
        asked = 0
        while "result" in response and (qs := questions(response)) and asked < 6:
            q = qs[0]
            asked += 1
            reply = pick(q, answers)
            if reply.isdigit() and 1 <= int(reply) <= len(q.options):
                reply = q.options[int(reply) - 1]
            print(f"  [{time.monotonic() - t0:.0f}s] {chat.status_text(response['result'])!r} "
                  f"asked_by={q.asked_by} -> {reply}", flush=True)
            t0 = time.monotonic()
            response = chat.send(answer_message(q, skip=True) if reply == SKIP else answer_message(q, reply))
        if "error" in response:
            print(f"  ERROR {response['error']}", flush=True)
            return
        result = response["result"]
        context_id = result.get("contextId")
        print(f"  [{time.monotonic() - t0:.0f}s] planner> ({result['status']['state']}) "
              f"{chat.answer_text(result) or chat.status_text(result)}", flush=True)


def main():
    wanted = [int(a) for a in sys.argv[1:]] or sorted(SCENARIOS)
    env = {**os.environ, "STRANDS_A2A_HITL_SECRET": secrets.token_hex(32)}
    logs = HERE / ("logs" if PORTS["mcp_server"] == 9100 else f"logs-{PORTS['mcp_server']}")
    logs.mkdir(exist_ok=True)
    procs = []
    try:
        for name in PORTS:
            module = name if name == "mcp_server" else f"agents.{name}"
            log = open(logs / f"{name}.log", "w")  # noqa: SIM115
            procs.append(subprocess.Popen([sys.executable, "-m", module], cwd=HERE, env=env, stdout=log,
                                          stderr=subprocess.STDOUT))
        for port in PORTS.values():
            wait_for(port)
        for number in wanted:
            try:
                play(number)
            except Exception as exc:  # keep going: one broken scenario should not cost the others
                print(f"  EXCEPTION {type(exc).__name__}: {exc}", flush=True)
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait(timeout=10)


if __name__ == "__main__":
    main()
