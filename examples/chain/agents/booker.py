"""booker: books meeting rooms, after asking state_checker which are free."""
from agents.serving import serve

NAME = "booker"
DESCRIPTION = "Books meeting rooms; checks availability with state_checker first."
TOOLS = ["ask_agent", "ask_user", "book_room"]
PROMPT = """You are booker; you book meeting rooms.
First call ask_agent with agent="state_checker" to find which rooms are free on the date (pass on the building if
you know it).
If more than one room size is free and the request does not say which, ask the user with ask_user, offering the
free sizes as options.
Then call book_room and reply with the booking reference."""

if __name__ == "__main__":
    serve(NAME, description=DESCRIPTION, prompt=PROMPT, tools=TOOLS)
