"""Start the tools server and the three agents, then the chat. Ctrl-C (or /quit) stops everything.

    python examples/chain/run.py              # the pod's model, from examples/chain/.env
    python examples/chain/run.py --scripted   # scripted models, no pod

Each server's output goes to examples/chain/logs/<name>.log (logs-<port base>/ with EXAMPLE_PORT_BASE).
"""
import os
import secrets
import socket
import subprocess
import sys
import time

from config import HERE, HOST, PORTS


def wait_for(port: int, seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            socket.create_connection((HOST, port), timeout=0.2).close()
            return
        except OSError:
            time.sleep(0.2)
    raise TimeoutError(f"nothing listens on port {port}; see examples/chain/logs/")


def main() -> None:
    env = {**os.environ, "STRANDS_A2A_HITL_SECRET": os.environ.get("STRANDS_A2A_HITL_SECRET") or secrets.token_hex(32)}
    if "--scripted" in sys.argv:
        env["EXAMPLE_MODEL"] = "scripted"
    logs = HERE / ("logs" if PORTS["mcp_server"] == 9100 else f"logs-{PORTS['mcp_server']}")
    logs.mkdir(exist_ok=True)
    processes = []
    try:
        for name in PORTS:
            module = name if name == "mcp_server" else f"agents.{name}"
            log = open(logs / f"{name}.log", "w")  # noqa: SIM115 (closed with the process)
            processes.append(subprocess.Popen([sys.executable, "-m", module], cwd=HERE, env=env, stdout=log,
                                              stderr=subprocess.STDOUT))
        for port in PORTS.values():
            wait_for(port)
        print("mcp_server, planner, booker and state_checker are up" + (" (scripted models)" if "--scripted" in sys.argv
                                                                   else ""))
        sys.path.insert(0, str(HERE))
        import chat

        chat.main()
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            process.wait(timeout=10)


if __name__ == "__main__":
    main()
