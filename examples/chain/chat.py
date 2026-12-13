"""A terminal chat with planner. Questions from any agent in the chain show up here; answer them, or /skip.

    python chat.py          (run.py starts the servers and this chat together)

Type a number to pick an option, /new to start a new conversation, /quit to leave.
"""
import json
import urllib.request
import uuid

from config import AGENT_URLS

from strands_a2a_hitl.client import answer_message, questions

PLANNER_URL = AGENT_URLS["planner"]


def send(message: dict) -> dict:
    body = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send", "params": {"message": message}}
    request = urllib.request.Request(PLANNER_URL, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=900) as response:
        return json.load(response)


def status_text(result: dict) -> str:
    parts = ((result.get("status") or {}).get("message") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts if p.get("kind") == "text")


def answer_text(result: dict) -> str:
    return "".join(p.get("text", "") for a in result.get("artifacts") or [] for p in a.get("parts") or []
                   if p.get("kind") == "text")


def main() -> None:
    print(__doc__.strip().splitlines()[-1])
    context_id = None
    while True:
        text = input("\nyou> ").strip()
        if text == "/quit":
            return
        if text == "/new":
            context_id = None
            print("(new conversation)")
            continue
        if not text:
            continue
        message = {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()),
                   "parts": [{"kind": "text", "text": text}]}
        if context_id:
            message["contextId"] = context_id
        response = send(message)
        while "result" in response and (open_questions := questions(response)):
            question = open_questions[0]  # one at a time; the agent asks any others again
            print(f"\n{status_text(response['result'])}   [asked_by: {' > '.join(question.asked_by)}]")
            reply = input("answer> ").strip()
            if reply == "/skip":
                response = send(answer_message(question, skip=True))
                continue
            if reply.isdigit() and 1 <= int(reply) <= len(question.options):
                reply = question.options[int(reply) - 1]
            response = send(answer_message(question, reply))
        if "error" in response:
            print(f"\nerror: {response['error']}")
            continue
        result = response["result"]
        context_id = result.get("contextId")
        state = result["status"]["state"]
        print(f"\nplanner> {answer_text(result) or status_text(result)}" + ("" if state == "completed" else
                                                                        f"   [task {state}]"))


if __name__ == "__main__":
    main()
