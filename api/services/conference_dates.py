"""Which dates a conference series falls on. Pure date arithmetic, no database.

A rule only proposes dates. What really happens is the list of sessions, which
the chief changes freely; ``crud/conferences.py`` keeps the two in step.
"""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta

NONE, WEEKLY, MONTHLY = "none", "weekly", "monthly"
RECURRENCES = [NONE, WEEKLY, MONTHLY]
LAST = -1  # month_week: the last such weekday of the month


@dataclass(frozen=True)
class Rule:
    """``none``: dates picked by hand. ``weekly``: every ``interval_weeks`` weeks.
    ``monthly``: the ``month_week``-th (1 to 4, or -1 for the last) ``weekday``.
    ``weekday`` is 0 for Monday to 6 for Sunday.
    """

    recurrence: str
    start: date | None = None
    end: date | None = None
    interval_weeks: int = 1
    weekday: int | None = None
    month_week: int | None = None

    @property
    def repeats(self) -> bool:
        return self.recurrence != NONE


def month_week_of(day: date) -> int:
    """1 to 4, or -1 for a fifth one, which not every month has."""
    week = (day.day - 1) // 7 + 1
    return LAST if week == 5 else week


def is_last_of_month(day: date) -> bool:
    return (day + timedelta(days=7)).month != day.month


def _in_month(year: int, month: int, weekday: int, month_week: int) -> date:
    if month_week == LAST:
        last = date(year, month, monthrange(year, month)[1])
        return last - timedelta(days=(last.weekday() - weekday) % 7)
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (month_week - 1))


def occurrences(rule: Rule, first: date, last: date) -> list[date]:
    """The dates of ``rule`` from ``first`` to ``last``, both included."""
    if not rule.repeats or rule.start is None:
        return []
    if rule.end is not None:
        last = min(last, rule.end)
    first = max(first, rule.start)
    if first > last:
        return []
    if rule.recurrence == WEEKLY:
        step = timedelta(weeks=rule.interval_weeks)
        anchor = rule.start + timedelta(days=(rule.weekday - rule.start.weekday()) % 7)
        day = anchor + step * max(0, -(-(first - anchor).days // step.days))
        found = []
        while day <= last:
            found.append(day)
            day += step
        return found
    months = range(first.year * 12 + first.month - 1, last.year * 12 + last.month)
    days = [_in_month(m // 12, m % 12 + 1, rule.weekday, rule.month_week) for m in months]
    return [day for day in days if first <= day <= last]


def next_slot(rule: Rule, after: date) -> date | None:
    """The first date of ``rule`` later than ``after``."""
    if not rule.repeats:
        return None
    first = after + timedelta(days=1)
    reach = max(first, rule.start) + timedelta(weeks=max(rule.interval_weeks, 9) + 1)
    found = occurrences(rule, first, reach)
    return found[0] if found else None


def period_of(recurrence: str, day: date):
    """The week or month a date is "the" session of."""
    if recurrence == MONTHLY:
        return day.year, day.month
    return day - timedelta(days=day.weekday())


def aligned_start(old_rule: Rule, new_rule: Rule) -> date | None:
    """Where ``new_rule`` has to start to keep the weeks or months of ``old_rule``.

    A conference that began on Thursday the 3rd and moves to Wednesdays began,
    as it were, on the 2nd. Counting from the 3rd would put it a week later.
    """
    if old_rule.recurrence != new_rule.recurrence or not new_rule.repeats:
        return new_rule.start
    if new_rule.recurrence == MONTHLY:
        start = new_rule.start
        return min(start, _in_month(start.year, start.month, new_rule.weekday, new_rule.month_week))
    first = old_rule.start + timedelta(days=(old_rule.weekday - old_rule.start.weekday()) % 7)
    return period_of(WEEKLY, first) + timedelta(days=new_rule.weekday)


def pair_slots(old_rule: Rule, new_rule: Rule, old: list[date], new: list[date],
               in_order: bool = False) -> dict[date, date]:
    """The new date each old date turns into; a date that is dropped is left out.

    Moving a conference from Thursday to Wednesday must take the presenters
    along, each within the same week (or month). ``in_order`` pairs the first
    with the first and so on instead. Between weekly and monthly, only dates
    that both rules have are the same session.
    """
    if old_rule.recurrence != new_rule.recurrence:
        return {day: day for day in set(old) & set(new)}
    same_rhythm = old_rule.interval_weeks == new_rule.interval_weeks
    if not in_order:
        periods = {period_of(new_rule.recurrence, day): day for day in new}
        pairs = {day: periods[period_of(new_rule.recurrence, day)] for day in old
                 if period_of(new_rule.recurrence, day) in periods}
        if pairs or not same_rhythm:
            return pairs
        new = [day for day in new if old and day >= old[0]]
    return dict(zip(old, new))
