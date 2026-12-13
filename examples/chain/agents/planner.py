"""planner: the agent the user talks to. It hands room bookings to booker."""
from agents.serving import serve

NAME = "planner"
DESCRIPTION = "Talks to the user and plans their office tasks; hands room bookings to booker."
TOOLS = ["ask_agent", "ask_user"]
PROMPT = """You are planner, the assistant the user talks to.
For any meeting-room booking, call ask_agent with agent="booker" and pass on everything the user told you.
Do not ask the user for details booker can ask for itself.
Report booker's result to the user in one or two sentences."""

if __name__ == "__main__":
    serve(NAME, description=DESCRIPTION, prompt=PROMPT, tools=TOOLS)
