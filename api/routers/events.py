"""``/api/events``: conference sessions in the shape of the first version.

Kept for the current Conferences page. New code uses ``/api/conferences``; see
``crud/presentations.py`` for how the two relate. Writes are chief-only; fellows
may read. Weekly repeats are made at create time, one session each (max 52).
"""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from crud import call as crud_call
from crud import conferences as crud_conferences
from crud import fellows as crud_fellows
from crud import presentations as crud_presentations
from crud import settings as crud_settings
from database import get_db
from models import ConferenceSession
from schemas import (
    CallDate,
    EventCreateRequest,
    EventListResponse,
    EventResponse,
    EventUpdateRequest,
    PresenterTallyResponse,
    PresenterTallyRow,
)
from services import call_logic, clock

router = APIRouter()

_TALLY_NOTE = "Counts journal-club presentations and events presented, per active {many}."


def check_range(start: date | None, end: date | None) -> None:
    if start and end and start > end:
        raise HTTPException(status_code=422, detail="start must be on or before end")


def default_range(start: date | None, end: date | None) -> tuple[date, date]:
    """Academic year containing today (or the given bound), like /api/call/tally."""
    check_range(start, end)
    if start is None and end is None:
        return call_logic.academic_year(clock.today())
    if start is None:
        return call_logic.academic_year(end)
    if end is None:
        return call_logic.academic_year(start)
    return start, end


def _event_response(row: ConferenceSession) -> EventResponse:
    return EventResponse(
        id=row.id,
        date=row.date,
        start_time=row.start_time,
        title=crud_conferences.display_title(row),
        kind=crud_presentations.kind_of(row),
        presenter_fellow_id=row.presenters[0].fellow_id if row.presenters else None,
        presenter_name=crud_conferences.presenter_names(row) or None,
        location=row.location,
        note=row.note,
        created_at=row.created_at,
    )


def _active_presenter(db: Session, fellow_id: str) -> dict:
    fellow = crud_fellows.get_fellow_by_id(db, fellow_id)
    if not fellow:
        raise HTTPException(status_code=404, detail=f"Person with id '{fellow_id}' not found")
    if fellow.role != "fellow" or not fellow.active:
        many = crud_settings.trainee_words(db)["many"]
        raise HTTPException(status_code=422, detail=f"Only active {many} can present")
    return {"fellow_id": fellow.id}


@router.get("", response_model=EventListResponse)
def list_events(
    start: CallDate | None = None,
    end: CallDate | None = None,
    db: Session = Depends(get_db),
):
    check_range(start, end)
    return EventListResponse(
        events=[_event_response(row) for row in crud_presentations.list_events(db, start, end)])


@router.get("/presenter-tally", response_model=PresenterTallyResponse)
def presenter_tally(
    start: CallDate | None = None,
    end: CallDate | None = None,
    db: Session = Depends(get_db),
):
    start, end = default_range(start, end)
    counts = {fellow.id: {"name": fellow.name, "presentations": 0, "events": 0}
              for fellow in crud_call.active_fellows(db)}
    for row in crud_conferences.list_sessions(db, start, end, archived=True):
        column = "presentations" if crud_presentations.is_presentation(row) else "events"
        for presenter in row.presenters:
            if presenter.fellow_id in counts:
                counts[presenter.fellow_id][column] += 1
    fellows = [PresenterTallyRow(fellow_id=fellow_id, total=row["presentations"] + row["events"], **row)
               for fellow_id, row in counts.items()]
    fellows.sort(key=lambda row: row.name)
    return PresenterTallyResponse(
        start=start, end=end,
        note=_TALLY_NOTE.format(many=crud_settings.trainee_words(db)["many"]),
        fellows=fellows)


@router.post("", response_model=EventListResponse, status_code=201)
def create_event(body: EventCreateRequest, db: Session = Depends(get_db)):
    kind = body.kind or "other"
    values = {"title": body.title, "start_time": body.start_time, "location": body.location,
              "note": body.note}
    if body.presenter_fellow_id:
        values["presenters"] = [_active_presenter(db, body.presenter_fellow_id)]
    series = crud_presentations.series_for(db, kind)
    created, _ = crud_conferences.create_sessions(
        db, series, [body.date + timedelta(weeks=n) for n in range(body.repeats)], values,
        kind=kind, same_day=True)
    return EventListResponse(events=[_event_response(row) for row in created])


@router.put("/{event_id}", response_model=EventResponse)
def update_event(event_id: str, body: EventUpdateRequest, db: Session = Depends(get_db)):
    row = crud_conferences.get_session(db, event_id)
    changes = body.model_dump(exclude_unset=True)
    for field in ("date", "title", "kind"):
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=422, detail=f"'{field}' cannot be null")
    if "presenter_fellow_id" in changes:
        presenter_id = changes.pop("presenter_fellow_id")
        # The old form knows one presenter. Left as it was, the others stay too.
        if presenter_id != (row.presenters[0].fellow_id if row.presenters else None):
            changes["presenters"] = [_active_presenter(db, presenter_id)] if presenter_id else []
    if changes.get("title") == crud_conferences.display_title(row):
        changes.pop("title")  # it may be the article's or the conference's name
    kind = changes.pop("kind", None)
    if kind and kind != crud_presentations.kind_of(row):
        series = crud_presentations.series_for(db, kind)
        changes.update({"series_id": series.id} if series else {"series_id": None, "kind": kind})
    return _event_response(crud_conferences.update_session(db, row, changes))


@router.delete("/{event_id}")
def delete_event(event_id: str, db: Session = Depends(get_db)):
    crud_conferences.delete_session(db, crud_conferences.get_session(db, event_id))
    return {"message": "Event deleted"}
