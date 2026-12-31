"""Dashboard endpoints (spec: phase 5, prefix /api/dashboard).

One response for the home page: today's on-call, next weekend's call, the
next 14 days of conference sessions,
today's rotation entries, active announcements (pinned first), project
target dates within 60 days, pending request counts, and — when a
``fellow_id`` is given — that fellow's next 5 shifts. ``today`` is an
optional ISO date so tests can pin the clock.
"""

from datetime import date, time, timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from crud import backup as crud_backup
from crud import call as crud_call
from crud import conferences as crud_conferences
from crud import hub as crud_hub
from crud import presentations as crud_presentations
from crud import rotations as crud_rotations
from crud import settings as crud_settings
from database import get_db
from schemas import (
    CallDate,
    DashboardAnnouncement,
    DashboardBackup,
    DashboardEvent,
    DashboardProjectTarget,
    DashboardResponse,
    DashboardRotationEntry,
    DashboardShift,
)
from services import clock
from services.access_policy import request_role
from services.auth_service import CHIEF

router = APIRouter()

UPCOMING_DAYS = 14
PROJECT_WINDOW_DAYS = 60
FELLOW_SHIFT_LIMIT = 5


def _shift_dto(shift, type_row, fellow) -> DashboardShift:
    return DashboardShift(
        id=str(shift.id),
        date=shift.date,
        shift_type_key=type_row.key,
        shift_type_name=type_row.name,
        shift_type_color=type_row.color,
        fellow_id=str(fellow.id),
        fellow_name=fellow.name,
        draft=shift.draft,
    )


def _upcoming(db: Session, today: date) -> list[DashboardEvent]:
    """Conference sessions for the next 14 days, without cancelled ones."""
    horizon = today + timedelta(days=UPCOMING_DAYS)
    holidays = crud_call.holiday_names(db)
    items: list[DashboardEvent] = []
    for row in crud_conferences.list_sessions(db, today, horizon):
        presentation = crud_presentations.is_presentation(row)
        items.append(
            DashboardEvent(
                id=row.id,
                series_id=row.series_id,
                series_name=row.series.name if row.series else None,
                color=row.series.color if row.series else None,
                holiday=holidays.get(row.date),
                date=row.date,
                kind="presentation" if presentation else "event",
                title=crud_conferences.display_title(row),
                event_kind=None if presentation else crud_presentations.kind_of(row),
                start_time=row.start_time,
                location=row.location,
                presenter_name=crud_conferences.presenter_names(row) or None,
            )
        )
    # All-day items (no start time) lead their day; ties break on title.
    items.sort(
        key=lambda item: (
            item.date,
            item.start_time is not None,
            item.start_time or time.min,
            item.title,
        )
    )
    return items


def _rotations_today(db: Session, today: date) -> list[DashboardRotationEntry]:
    schedule = crud_rotations.get_current_schedule(db)
    if schedule is None:
        return []
    payload = crud_rotations.load_payload(schedule)
    iso = today.isoformat()
    return [
        DashboardRotationEntry(
            date=entry["date"],
            fellow_name=entry.get("fellow_name") or "",
            rotation=entry.get("rotation"),
            am=entry.get("am"),
            pm=entry.get("pm"),
        )
        for entry in payload.get("entries", [])
        if entry.get("date") == iso
    ]


def _announcements(db: Session, today: date) -> list[DashboardAnnouncement]:
    return [
        DashboardAnnouncement(
            id=str(row.id),
            title=row.title,
            body=row.body,
            pinned=row.pinned,
            expires_on=row.expires_on,
        )
        for row in crud_hub.list_announcements(db, active_only=True, today=today)
    ]


def _project_targets(db: Session, today: date) -> list[DashboardProjectTarget]:
    horizon = today + timedelta(days=PROJECT_WINDOW_DAYS)
    return [
        DashboardProjectTarget(
            id=str(row.id), title=row.title, stage=row.stage, target_date=row.target_date
        )
        for row in crud_hub.project_targets(db, today, horizon)
    ]


def _backup(db: Session, today: date) -> DashboardBackup | None:
    """This week's backup person, only while the chief has backup on."""
    if not crud_settings.get_value(db, "backup_enabled"):
        return None
    row = crud_backup.current_backup(db, today)
    if row is None:
        return None
    return DashboardBackup(
        week_start=row.week_start,
        week_end=crud_backup.week_end(row.week_start),
        fellow_id=str(row.fellow_id),
        fellow_name=row.fellow.name,
        draft=row.draft,
    )


@router.get("", response_model=DashboardResponse)
def get_dashboard(
    request: Request,
    fellow_id: str | None = None,
    today: CallDate | None = None,
    db: Session = Depends(get_db),
):
    today = today or clock.today()
    # "Next weekend" = the Saturday of the upcoming weekend. On a Sunday the
    # weekend is already under way, so map back to yesterday (Saturday).
    days_to_saturday = -1 if today.weekday() == 6 else (5 - today.weekday()) % 7
    weekend_start = today + timedelta(days=days_to_saturday)
    weekend_end = weekend_start + timedelta(days=1)

    on_call = [
        _shift_dto(shift, type_row, fellow)
        for shift, type_row, fellow in crud_call.list_shift_rows(db, today, today)
    ]
    next_weekend = [
        _shift_dto(shift, type_row, fellow)
        for shift, type_row, fellow in crud_call.list_shift_rows(db, weekend_start, weekend_end)
    ]

    fellow_shifts: list[DashboardShift] = []
    if fellow_id:
        fellow_shifts = [
            _shift_dto(shift, type_row, fellow)
            for shift, type_row, fellow in crud_hub.next_shifts_for_fellow(
                db, fellow_id, today, FELLOW_SHIFT_LIMIT
            )
        ]

    pending_time_off, pending_swaps = crud_hub.pending_counts(db)
    return DashboardResponse(
        today=today,
        on_call_today=on_call,
        next_weekend=next_weekend,
        next_weekend_start=weekend_start,
        upcoming=_upcoming(db, today),
        rotations_today=_rotations_today(db, today),
        announcements=_announcements(db, today),
        project_targets=_project_targets(db, today),
        pending_time_off=pending_time_off,
        pending_swaps=pending_swaps,
        pending_documents=crud_hub.held_documents(db) if request_role(request) == CHIEF else 0,
        fellow_shifts=fellow_shifts,
        backup=_backup(db, today),
    )