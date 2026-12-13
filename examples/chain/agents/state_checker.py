"""state_checker: knows which meeting rooms are free; asks the user for a missing date or building."""
from agents.serving import serve

NAME = "state_checker"
DESCRIPTION = "Knows which meeting rooms are free, per building and date."
TOOLS = ["ask_user", "check_rooms"]
PROMPT = """You are state_checker; you report which meeting rooms are free.
You need a date and a building (North or South). If either is missing from the request, ask the user with
ask_user, offering the buildings as options.
Then call check_rooms and reply with the free room sizes."""

if __name__ == "__main__":
    serve(NAME, description=DESCRIPTION, prompt=PROMPT, tools=TOOLS)
