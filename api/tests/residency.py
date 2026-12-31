"""A made-up residency of 100 for the tests of large programs.

40 interns, 30 second years and 30 third years. Four services side by side:
wards (interns), a senior service (levels 2 and 3), an ICU team of 20 and a
cardiology team of 20 that shares 10 people with the ICU and has 10 interns.
Holidays and a back-up call are open to everybody.
"""

from crud import call as crud_call
from crud import fellows as crud_fellows

LEVELS = [1] * 40 + [2] * 30 + [3] * 30
ICU, CARDS = range(40, 60), range(30, 50)
TYPES = [  # key, weight, days, people a day, levels, group
    ("ward_night", 1.0, "weekday", 3, [1], None),
    ("ward_weekend", 2.0, "weekend", 3, [1], None),
    ("senior_night", 1.0, "weekday", 2, [2, 3], None),
    ("senior_weekend", 2.0, "weekend", 2, [2, 3], None),
    ("icu_call", 1.5, "any", 1, [], "ICU team"),
    ("cards_call", 1.0, "any", 1, [], "Cardiology team"),
    ("holiday", 3.0, "holiday", 4, [], None),
    ("jeopardy", 0.5, "any", 1, [], None),
]


def build(client, db) -> list[str]:
    """Everything through the API except the people. Returns their ids in order."""
    created, _ = crud_fellows.create_many(db, [
        {"name": f"Resident {number:03d}", "role": "fellow", "training_year": level}
        for number, level in enumerate(LEVELS)])
    people = [str(person.id) for person in created]
    groups = {}
    for name, members in (("ICU team", ICU), ("Cardiology team", CARDS)):
        body = {"name": name, "members": [{"fellow_id": people[i]} for i in members]}
        groups[name] = client.post("/api/call/groups", json=body).json()["id"]
    for name, level in (("Interns", 1), ("Third years", 3)):
        assert client.post("/api/call/groups",
                           json={"name": name, "levels": [level]}).status_code == 201
    for key, weight, days, needed, levels, group in TYPES:
        response = client.post("/api/call/shift-types", json={
            "key": key, "name": key.replace("_", " "), "weight": weight, "days": days,
            "people_needed": needed, "eligible_levels": levels,
            "eligible_group_ids": [groups[group]] if group else []})
        assert response.status_code == 201, response.text
    assert len(crud_call.list_shift_types(db)) == len(TYPES)
    return people


def team(number: int) -> str:
    """Whose possibilities are the same, for a table of results."""
    level = LEVELS[number]
    return f"PGY-{level}" + (" + ICU" if number in ICU else "") + (
        " + cards" if number in CARDS else "")
