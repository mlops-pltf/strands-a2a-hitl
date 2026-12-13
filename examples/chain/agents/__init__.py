"""The three agents. Each module defines one agent; run it with `python -m agents.<name>`.

    user --> planner --ask_agent--> booker --ask_agent--> state_checker
                                   (book_room)            (check_rooms)
             every agent can ask the user with ask_user; questions go up the chain, answers come back down
"""
