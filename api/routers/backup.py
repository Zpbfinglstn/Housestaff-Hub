"""Weekly backup person endpoints (spec: phase B.9, prefix /api/call).

Reads are open to everyone (a fellow may see who is on backup); the writes
are chief-only: nothing here is added to FELLOW_WRITE_ROUTES, so the central
access policy refuses fellows automatically. Backup weeks are not call points
and never touch ``call_shifts``. The chief toggles surfacing with the
``backup_enabled`` setting; while it is off the dashboard and the ICS feed
omit the backup person entirely.
"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from crud import backup as crud_backup
from crud import settings as crud_settings
from database import get_db
from models import BackupWeek
from routers.call import active_fellow
from schemas import (
    BackupFillRequest,
    BackupFillResponse,
    BackupWeekCreateRequest,
    BackupWeekListResponse,
    BackupWeekResponse,
    CallDate,
)

router = APIRouter()


def _week_response(row) -> BackupWeekResponse:
    return BackupWeekResponse(
        id=str(row.id),
        week_start=row.week_start,
        week_end=crud_backup.week_end(row.week_start),
        fellow_id=str(row.fellow_id),
        fellow_name=row.fellow.name,
        draft=row.draft,
    )


def _check_monday(week_start: date) -> None:
    if week_start.weekday() != 0:
        raise HTTPException(status_code=422, detail="week_start must be a Monday")


@router.get("/backup-weeks", response_model=BackupWeekListResponse)
def list_backup_weeks(
    start: CallDate | None = None,
    end: CallDate | None = None,
    db: Session = Depends(get_db),
):
    if start and end and start > end:
        raise HTTPException(status_code=422, detail="start must be on or before end")
    return BackupWeekListResponse(
        enabled=bool(crud_settings.get_value(db, "backup_enabled")),
        weeks=[_week_response(row) for row in crud_backup.list_weeks(db, start, end)],
    )


@router.post("/backup-weeks", response_model=BackupWeekResponse, status_code=201)
def assign_backup_week(request: BackupWeekCreateRequest, db: Session = Depends(get_db)):
    """Set one week by hand; the week must be a Monday and still free."""
    _check_monday(request.week_start)
    fellow = active_fellow(db, request.fellow_id)
    existing = db.query(BackupWeek).filter(
        BackupWeek.week_start == request.week_start).first()
    if existing:
        raise HTTPException(
            status_code=409, detail="That week already has a backup; clear it first")
    return _week_response(crud_backup.create_week(db, request.week_start, fellow))


@router.delete("/backup-weeks/{week_id}")
def clear_backup_week(week_id: str, db: Session = Depends(get_db)):
    row = crud_backup.get_week(db, week_id)
    if not row:
        raise HTTPException(status_code=404, detail="Backup week not found")
    crud_backup.delete_week(db, row)
    return {"message": "Backup week cleared"}


@router.post("/backup-weeks/fill", response_model=BackupFillResponse)
def fill_backup_weeks(request: BackupFillRequest, db: Session = Depends(get_db)):
    """Fill every free week overlapping the range, evenly and deterministically.

    Assigned weeks are never overwritten; weeks no eligible fellow can take
    are reported as unfilled.
    """
    if request.start > request.end:
        raise HTTPException(status_code=422, detail="start must be on or before end")
    created, unfilled = crud_backup.fill_range(db, request.start, request.end)
    return BackupFillResponse(
        filled=[_week_response(row) for row in created],
        unfilled=unfilled,
    )