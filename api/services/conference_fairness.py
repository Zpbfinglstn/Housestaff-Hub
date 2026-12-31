"""Whose turn it is to present. Pure and deterministic, no database.

Fewest turns in this series in the academic year of the session, then the
longest time to the nearest turn in this series, before or after. Then fewest
turns in all conferences that year, then the name.
"""

from dataclasses import dataclass
from datetime import date

from services.call_logic import academic_year

_NEVER = 10**6


@dataclass(frozen=True)
class Slot:
    session_id: str
    day: date
    open: int  # presenters still needed
    present: frozenset  # ids already presenting there


@dataclass(frozen=True)
class Pick:
    session_id: str
    person_id: str
    turns_this_year: int  # before this one
    last_turn: date | None  # the latest one before this session


def suggest(slots, people, available, turns, overall) -> list[Pick]:
    """Picks for ``slots``, taken in the order given.

    ``people``: ``(id, name)``. ``available(id, day)``: may be asked that day.
    ``turns`` and ``overall`` map an id to the dates it presents in this series
    and in every conference; the picks are added to both.
    """
    picks = []
    for slot in slots:
        first, last = academic_year(slot.day)

        def in_year(days):
            return sum(first <= day <= last for day in days)

        def rank(person):
            mine = turns.get(person[0], ())
            nearest = min((abs((slot.day - day).days) for day in mine), default=_NEVER)
            return (in_year(mine), -nearest, in_year(overall.get(person[0], ())),
                    person[1].casefold(), person[0])

        free = [person for person in people
                if person[0] not in slot.present
                and slot.day not in overall.get(person[0], ())
                and available(person[0], slot.day)]
        for person_id, _ in sorted(free, key=rank)[:max(slot.open, 0)]:
            mine = turns.setdefault(person_id, [])
            picks.append(Pick(slot.session_id, person_id, in_year(mine),
                              max((day for day in mine if day < slot.day), default=None)))
            mine.append(slot.day)
            if overall is not turns:
                overall.setdefault(person_id, []).append(slot.day)
    return picks
