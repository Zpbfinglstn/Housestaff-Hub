"""Draft and published months (the rows only; ``services/drafts.py`` hides them).

A month without a row is published. Nothing but the chief's own request ever
changes a status: undoing a fill leaves its months as they are.
"""

from collections import Counter
from datetime import date, timedelta

from sqlalchemy.orm import Session

from crud import backup as crud_backup
from crud import call as crud_call
from models import CallMonth
from services.audit import _serialize, record_change
from services.drafts import DRAFT, PUBLISHED


class AlreadyPublished(ValueError):
    """Shifts of these ``(year, month)`` pairs are visible to fellows already."""

    def __init__(self, months):
        super().__init__("already published")
        self.months = months


def month_bounds(year: int, month: int) -> tuple[date, date]:
    first = date(year, month, 1)
    following = (first + timedelta(days=31)).replace(day=1)
    return first, following - timedelta(days=1)


def months_between(start: date, end: date) -> list[tuple[int, int]]:
    numbers = range(start.year * 12 + start.month - 1, end.year * 12 + end.month)
    return [(number // 12, number % 12 + 1) for number in numbers]


def draft_months(db: Session) -> set[tuple[int, int]]:
    """Always empty for a viewer who may not see drafts."""
    return {(row.year, row.month)
            for row in db.query(CallMonth).filter(CallMonth.status == DRAFT)}


def overview(db: Session, start: date, end: date) -> list[dict]:
    """Every month touching the range, with how much is planned in all of it."""
    months = months_between(start, end)
    first, last = month_bounds(*months[0])[0], month_bounds(*months[-1])[1]
    drafts = draft_months(db)
    shifts = Counter((day.year, day.month) for day, *_ in crud_call.shift_facts(db, first, last))
    weeks = Counter()
    for row in crud_backup.list_weeks(db, first, last):
        weeks.update(months_between(row.week_start, crud_backup.week_end(row.week_start)))
    return [
        {"year": year, "month": month,
         "status": DRAFT if (year, month) in drafts else PUBLISHED,
         "shift_count": shifts[year, month], "backup_week_count": weeks[year, month]}
        for year, month in months
    ]


def _change(db: Session, year: int, month: int, status: str) -> tuple[CallMonth, dict | None]:
    """Add the change to the session; the caller commits and audits."""
    row = db.query(CallMonth).filter(CallMonth.year == year, CallMonth.month == month).first()
    before = _serialize(row)
    if row is None:
        row = CallMonth(year=year, month=month)
        db.add(row)
    row.status = status
    return row, before


def _audit(db: Session, row: CallMonth, before: dict | None) -> None:
    record_change(db, "call_month", "update", entity_id=f"{row.year}-{row.month:02d}",
                  before=before or {"year": row.year, "month": row.month, "status": PUBLISHED},
                  after=row)


def set_status(db: Session, year: int, month: int, status: str) -> None:
    if ((year, month) in draft_months(db)) == (status == DRAFT):
        return
    row, before = _change(db, year, month, status)
    db.commit()
    _audit(db, row, before)


def keep_as_draft(db: Session, months) -> list[tuple[CallMonth, dict | None]]:
    """Make ``months`` drafts without committing, ahead of filling them.

    The caller commits this together with the new shifts, so there is no moment
    at which fellows can see them, and then calls ``audit_kept``. Raises
    ``AlreadyPublished`` rather than hide shifts that fellows can see now.
    """
    todo = sorted(set(months) - draft_months(db))
    visible = [(year, month) for year, month in todo
               if crud_call.shift_facts(db, *month_bounds(year, month))]
    if visible:
        raise AlreadyPublished(visible)
    return [_change(db, year, month, DRAFT) for year, month in todo]


def audit_kept(db: Session, changes) -> None:
    for row, before in changes:
        _audit(db, row, before)
