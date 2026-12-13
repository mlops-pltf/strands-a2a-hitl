"""Scripted models for a run without the pod (EXAMPLE_MODEL=scripted): the wiring, not the model, is tested.

The scripts ignore what the user answers; each agent plays the same turns in every conversation.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))

from helpers import ScriptedModel  # noqa: E402

SCRIPTS = {
    "state_checker": [
        ["tool", "ask_user", {"question": "Which building?", "options": ["North", "South"]}],
        ["tool", "check_rooms", {"date": "Friday", "building": "North"}],
        ["text", "North on Friday: small and large rooms are free."],
    ],
    "booker": [
        ["tool", "ask_agent", {"agent": "state_checker", "question": "Which rooms are free on Friday?"}],
        ["tool", "ask_user", {"question": "Which room size?", "options": ["small", "large"]}],
        ["tool", "book_room", {"date": "Friday", "building": "North", "size": "large"}],
        ["text", "Booked the large room in North on Friday, reference BK-FRI-1."],
    ],
    "planner": [
        ["tool", "ask_agent", {"agent": "booker", "question": "Book a meeting room for Friday."}, "Asking booker."],
        ["text", "Done: booker booked the large room in North on Friday (BK-FRI-1)."],
    ],
}


def scripted_model(agent_name: str) -> ScriptedModel:
    return ScriptedModel(SCRIPTS[agent_name])
