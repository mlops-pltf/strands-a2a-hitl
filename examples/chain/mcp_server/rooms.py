"""Pretend meeting-room tools: the same rooms are free every day, and nothing is really booked."""

FREE_ROOMS = {"north": ["small", "large"], "south": ["medium"]}


def check_rooms(date: str, building: str) -> dict:
    """Which meeting rooms are free in a building on a date.

    Args:
        date: The date, e.g. "Friday" or "2026-12-18".
        building: "North" or "South".
    """
    rooms = FREE_ROOMS.get(building.strip().lower())
    if rooms is None:
        return {"error": f"There is no building called {building!r}; the buildings are North and South."}
    return {"date": date, "building": building, "free_rooms": rooms}


def book_room(date: str, building: str, size: str) -> dict:
    """Book a meeting room.

    Args:
        date: The date, e.g. "Friday".
        building: "North" or "South".
        size: "small", "medium" or "large".
    """
    if size.strip().lower() not in FREE_ROOMS.get(building.strip().lower(), []):
        return {"booked": False, "reason": f"No free {size} room in {building} on {date}."}
    return {"booked": True, "date": date, "building": building, "size": size, "reference": f"BK-{date[:3].upper()}-1"}
