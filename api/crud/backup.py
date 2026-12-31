"""The weekly backup person (spec: phase B.9).

One Monday-start week, one fellow, unique. The chief sets or clears a week by
hand, or fills a date range evenly: fewest backup weeks in the academic year
first, deterministic, skipping fellows with approved time off that week or an
exempt-rotation rule covering that week, never overwriting an assigned week,
and reporting the weeks it could not fill. Backup weeks are not call points:
they never touch ``call_shifts`` and the tally never sees them.
"""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from crud import call as crud_call
from crud import requests as crud_requests
from models import BackupWeek, Fellow
from services import call_context, call_logic
from services.audit import _serialize, record_change

WEEK_END_OFFSET = 6


def week_end(week_start: date) -> date:
    return week_start + timedelta(days=WEEK_END_OFFSET)


def list_weeks(db: Session, start: date | None = None, end: date | None = None) -> list[BackupWeek]:
    """Weeks overlapping ``[start, end]`` (a Monday-start week overlaps the
    range when its Monday is on or before ``end`` and within 6 days before
    ``start``), oldest first."""
    query = db.query(BackupWeek)
    if start is not None:
        query = query.filter(BackupWeek.week_start >= start - timedelta(days=WEEK_END_OFFSET))
    if end is not None:
        query = query.filter(BackupWeek.week_start <= end)
    return query.order_by(BackupWeek.week_start).all()


def get_week(db: Session, week_id: str) -> BackupWeek | None:
    return db.query(BackupWeek).filter(BackupWeek.id == week_id).first()


def assigned_weeks(db: Session) -> set[date]:
    return {row.week_start for row in db.query(BackupWeek)}


def create_week(db: Session, week_start: date, fellow: Fellow) -> BackupWeek:
    row = BackupWeek(week_start=week_start, fellow_id=fellow.id)
    db.add(row)
    db.commit()
    db.refresh(row)
    record_change(db, "backup_week", "create", entity_id=row.id, after=_serialize(row))
    return row


def delete_week(db: Session, row: BackupWeek) -> None:
    before = _serialize(row)
    db.delete(row)
    db.commit()
    record_change(db, "backup_week", "delete", entity_id=row.id, before=before)


def fill_range(db: Session, start: date, end: date) -> tuple[list[BackupWeek], list[date]]:
    """Fill the weeks overlapping ``[start, end]`` that have no backup yet.

    Returns ``(created, unfilled)``. Each week goes to the active fellow with
    the fewest backup weeks already in that week's academic year, ties broken
    by name; fellows with approved time off touching the week, or an
    exempt-rotation day inside it, are skipped. Weeks that already have a
    backup are left alone and never reported. One audit entry for the batch.
    """
    weeks = _weeks_overlapping(start, end)
    created: list[BackupWeek] = []
    unfilled: list[date] = []
    if not weeks:
        return created, unfilled

    # One pass of the facts every week needs.
    first, last = weeks[0], week_end(weeks[-1])
    time_off = crud_requests.approved_unavailable(db, first, last)
    blocks = call_context.rotation_blocks(db, first, last)
    fellows = crud_call.active_fellows(db)
    counts = _year_counts(db, weeks)
    taken = assigned_weeks(db)
    # A fellow is out for a week when approved time off or an exempt-rotation
    # day falls anywhere inside it.
    blocked: dict[str, set[date]] = {}
    for fellow_id, day in time_off | blocks.exempt:
        blocked.setdefault(fellow_id, set()).add(day - timedelta(days=day.weekday()))

    for week_start in weeks:
        if week_start in taken:
            continue  # never overwrite an assigned week
        year_start, _ = call_logic.academic_year(week_start)
        best: Fellow | None = None
        best_count = None
        for fellow in fellows:  # ordered by name, so ties are deterministic
            key = str(fellow.id)
            if week_start in blocked.get(key, ()):
                continue
            count = counts.get((key, year_start), 0)
            if best_count is None or count < best_count:
                best, best_count = fellow, count
        if best is None:
            unfilled.append(week_start)
            continue
        row = BackupWeek(week_start=week_start, fellow_id=best.id)
        db.add(row)
        created.append(row)
        taken.add(week_start)
        counts[(str(best.id), year_start)] = counts.get((str(best.id), year_start), 0) + 1
    db.commit()
    for row in created:
        db.refresh(row)
    if created:
        record_change(
            db, "backup_week", "create",
            after={"count": len(created), "source": "fill",
                   "weeks": [_serialize(r) for r in created]},
        )
    return created, unfilled


def _weeks_overlapping(start: date, end: date) -> list[date]:
    """Monday-start weeks that overlap ``[start, end]``, oldest first."""
    if end < start:
        return []
    first = start - timedelta(days=start.weekday())
    weeks = []
    monday = first
    while monday <= end:
        weeks.append(monday)
        monday += timedelta(days=7)
    return weeks


def _year_counts(db: Session, weeks: list[date]) -> dict[tuple[str, date], int]:
    """``(fellow id, academic-year start) -> backup weeks`` for every year the
    fill touches, so the same fellow is not picked twice while others catch up."""
    years = {call_logic.academic_year(week)[0] for week in weeks}
    counts: dict[tuple[str, date], int] = {}
    for row in db.query(BackupWeek).all():
        year_start = call_logic.academic_year(row.week_start)[0]
        if year_start in years:
            counts[(str(row.fellow_id), year_start)] = (
                counts.get((str(row.fellow_id), year_start), 0) + 1)
    return counts


def current_backup(db: Session, today: date) -> BackupWeek | None:
    """The backup for the week containing ``today``, if any."""
    monday = today - timedelta(days=today.weekday())
    return db.query(BackupWeek).filter(BackupWeek.week_start == monday).first()