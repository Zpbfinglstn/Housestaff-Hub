"""Loads what the pure call modules need, once, for every router that asks.

``services/call_logic.py`` and ``services/call_rules.py`` never touch the
database; the pairs and shifts they work on are put together here.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from crud import call as crud_call
from crud import call_pools as crud_pools
from crud import call_rules as crud_rules
from crud import fellows as crud_fellows
from crud import rotations as crud_rotations
from services import call_logic, call_rules


@dataclass(frozen=True)
class RotationBlocks:
    """What the rules make of the schedule between two dates."""

    active: bool                      # any rule that needs the schedule
    exempt: frozenset                 # (fellow id, date)
    no_call: frozenset                # (fellow id, date)
    make_up_exempt: bool
    schedule: call_rules.RotationDays


def load_schedule(db: Session, entries: list[dict] | None = None) -> call_rules.RotationDays:
    return call_rules.read_schedule(
        crud_rotations.all_entries(db) if entries is None else entries,
        [(str(person.id), person.name) for person in crud_fellows.list_fellows(db)],
        {alias.name_key: alias.fellow_id for alias, _ in crud_rules.list_aliases(db)},
    )


def rotation_blocks(db: Session, start: date, end: date) -> RotationBlocks:
    rules = crud_rules.get_rules(db)
    active = bool(rules["exempt_rotations"] or rules["no_call_sessions"])
    schedule = load_schedule(db) if active else call_rules.RotationDays()
    return RotationBlocks(
        active=active,
        exempt=call_rules.exempt_pairs(schedule, rules["exempt_rotations"],
                                       crud_call.holiday_dates(db), start, end),
        no_call=call_rules.no_call_pairs(schedule, rules["no_call_sessions"], start, end),
        make_up_exempt=rules["make_up_exempt_call"],
        schedule=schedule,
    )


def holiday_memory(db: Session, start: date, end: date) -> tuple[frozenset, dict]:
    """See ``call_logic.holiday_memory``."""
    first = call_logic.academic_year(start)[0]
    since = date(first.year - 2, first.month, first.day)
    return call_logic.holiday_memory(
        start, end, crud_call.holiday_names(db), crud_call.shift_facts(db, since, end))


def reasons(db: Session, assignments, time_off: frozenset) -> list[str]:
    """Why each ``(date, type_key, fellow_id)`` of a final plan is there.

    Reads the stored shifts, so call it before the plan is written. Preview and
    apply both use it, so the same plan gets the same words.
    """
    if not assignments:
        return []
    first = min(d for d, _, _ in assignments)
    last = max(d for d, _, _ in assignments)
    year_start = call_logic.academic_year(first)[0]
    year_end = call_logic.academic_year(last)[1]
    blocks = rotation_blocks(db, year_start, year_end)
    return call_logic.explain_assignments(
        assignments,
        crud_call.shift_facts(db, year_start, year_end),
        [str(f.id) for f in crud_call.active_fellows(db)],
        crud_call.weights_map(db),
        crud_call.holiday_dates(db),
        time_off,
        exempt=blocks.exempt,
        no_call=blocks.no_call,
        rather_not=crud_rules.preference_pairs(db, first, last),
        repeat_holiday=holiday_memory(db, first, last)[0],
        make_up_exempt=blocks.make_up_exempt,
        pools=crud_pools.load_pools(db),
    )


def reason_spans(db: Session, assignments) -> list[tuple[date, date]]:
    """First and last day of the shifts each reason counted, in the same order.

    A reason must stay hidden while one of those months is a draft. Call it
    before the plan is written, like ``reasons``.
    """
    if not assignments:
        return []
    days = [d for d, _, _ in assignments]
    counted = sorted(
        {d for d, *_ in crud_call.shift_facts(
            db, call_logic.academic_year(min(days))[0], call_logic.academic_year(max(days))[1])}
        | set(days))
    holidays = crud_call.holiday_dates(db)
    spans = {}
    for d in set(days):
        first, last = call_logic.academic_year(d)
        year = [c for c in counted if first <= c <= last]
        # A holiday's reason also says whether the fellow worked it the year before.
        spans[d] = (first.replace(year=first.year - 1) if d in holidays else year[0], year[-1])
    return [spans[d] for d in days]


def receiving_warnings(db: Session, fellow_id: str, shifts) -> dict[tuple, list[dict]]:
    """For each ``(day, type_key)``: the checks that giving this fellow such a
    shift would add."""
    shifts = sorted(set(shifts))
    if not shifts:
        return {}
    days = [day for day, _ in shifts]
    pad = timedelta(days=366)  # far beyond any spacing rule
    worked = {
        day for day, _, worker, _ in crud_call.shift_facts(db, days[0] - pad, days[-1] + pad)
        if worker == fellow_id
    }
    blocks, pools = rotation_blocks(db, days[0], days[-1]), crud_pools.load_pools(db)
    return {
        (day, key): call_logic.swap_new_warnings(worked, day)
        + call_logic.blocked_warnings(fellow_id, [day], blocks.exempt, blocks.no_call)
        + call_logic.eligibility_warnings(fellow_id, [(day, key)], pools)
        for day, key in shifts
    }
