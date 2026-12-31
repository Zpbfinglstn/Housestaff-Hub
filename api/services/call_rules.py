"""What the rotation schedule says about call (pure, no database).

The parsed rotation CSV is a list of ``{date, fellow_name, rotation, am, pm}``.
Real files have weekday columns only, and an empty cell gives no entry, so a
day without an entry takes the person's latest earlier one:

- Sat and Sun take Friday's rotation; a blank Thursday takes Wednesday's.
- A blank Monday takes the previous week's last entry, if the person was in the
  schedule that week.
- A week without any entry for a person is not covered for them. Nothing is
  assumed about it, and nobody is exempt in it.

An exempt rotation blocks weekday call, weekend/holiday call, or both, as the
chief ticked. A no-call session is read from the day's own AM and PM text and
blocks that one date; it is never carried to another day.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta

from services.call_logic import is_weekend, name_key


@dataclass(frozen=True)
class RotationDays:
    """The rotation schedule by fellow id and date. Names are ``name_key``s."""

    rotations: dict = field(default_factory=dict)  # fellow id -> {date: names}
    sessions: dict = field(default_factory=dict)   # fellow id -> {date: names}
    covered: frozenset = frozenset()               # dates the schedule speaks about
    unmatched: tuple = ()                          # names that are nobody we know


def _carry(dated: Mapping) -> dict:
    """Fill the days without an entry in every week that has one."""
    filled = {}
    for monday in sorted({d - timedelta(days=d.weekday()) for d in dated}):
        current = filled.get(monday - timedelta(days=1))
        for offset in range(7):
            day = monday + timedelta(days=offset)
            current = dated.get(day, current)
            if current is not None:
                filled[day] = current
    return filled


def match_people(names: Iterable[str], people: Iterable[tuple[str, str]],
                 aliases: Mapping[str, str]) -> dict[str, str]:
    """``{name in the CSV: fellow id}`` for every name that can be placed.

    An alias wins, then the exact name, then the name in any case. Two people
    whose names differ only in case are never guessed between.
    """
    exact, loose = {}, {}
    for fellow_id, name in people:
        exact[name] = fellow_id
        loose.setdefault(name_key(name), set()).add(fellow_id)
    matched = {}
    for name in names:
        candidates = loose.get(name_key(name), set())
        found = aliases.get(name_key(name)) or exact.get(name) or (
            next(iter(candidates)) if len(candidates) == 1 else None)
        if found:
            matched[name] = found
    return matched


def read_schedule(entries: Iterable[dict], people: Iterable[tuple[str, str]],
                  aliases: Mapping[str, str]) -> RotationDays:
    entries = list(entries)
    names = list(dict.fromkeys(entry["fellow_name"] for entry in entries))
    who = match_people(names, people, aliases)
    rotations, sessions, dates = {}, {}, {}
    for entry in entries:
        day = date.fromisoformat(entry["date"])
        dates[day] = True
        fellow_id = who.get(entry["fellow_name"])
        if fellow_id is None:
            continue
        # Two rows for one person (or two names for them) both count.
        rotations.setdefault(fellow_id, {}).setdefault(day, set()).add(
            name_key(entry.get("rotation")))
        sessions.setdefault(fellow_id, {}).setdefault(day, set()).update(
            name_key(entry.get(part)) for part in ("am", "pm") if entry.get(part))
    return RotationDays(
        rotations={fid: _carry(days) for fid, days in rotations.items()},
        sessions=sessions,
        covered=frozenset(_carry(dates)),
        unmatched=tuple(name for name in names if name not in who),
    )


def exempt_pairs(schedule: RotationDays, rules: Iterable[dict], holidays,
                 start: date, end: date) -> frozenset:
    """``(fellow id, date)`` on a rotation exempt from that day's kind of call."""
    rules = list(rules)
    on_weekdays = {name_key(r["name"]) for r in rules if r["exempt_weekdays"]}
    on_weekends = {name_key(r["name"]) for r in rules if r["exempt_weekends"]}

    def blocked(day, names):
        kind = on_weekends if is_weekend(day) or day in holidays else on_weekdays
        return bool(kind & names)

    return frozenset(
        (fid, day)
        for fid, days in schedule.rotations.items() for day, names in days.items()
        if start <= day <= end and blocked(day, names)
    )


def no_call_pairs(schedule: RotationDays, session_names: Iterable[str],
                  start: date, end: date) -> frozenset:
    """``(fellow id, date)`` with a no-call session on that very date."""
    wanted = {name_key(name) for name in session_names}
    return frozenset(
        (fid, day)
        for fid, days in schedule.sessions.items() for day, names in days.items()
        if start <= day <= end and wanted & names
    )


def date_ranges(days: Iterable[date]) -> list[dict]:
    """Single dates joined into ``{"start", "end"}`` stretches."""
    ranges = []
    for day in sorted(days):
        if ranges and ranges[-1]["end"] == day - timedelta(days=1):
            ranges[-1]["end"] = day
        else:
            ranges.append({"start": day, "end": day})
    return ranges


def missing_days(schedule: RotationDays, fellow_ids: Iterable[str],
                 start: date, end: date) -> tuple[list[date], dict[str, int]]:
    """Dates nobody is scheduled for, and per fellow the days only they lack."""
    span = [start + timedelta(days=k) for k in range((end - start).days + 1)]
    uncovered = [d for d in span if d not in schedule.covered]
    lacking = {}
    for fid in fellow_ids:
        own = schedule.rotations.get(fid, {})
        days = sum(1 for d in span if d in schedule.covered and d not in own)
        if days:
            lacking[fid] = days
    return uncovered, lacking
