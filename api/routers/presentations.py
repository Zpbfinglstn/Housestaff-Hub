"""``/api/schedule``: journal club presentations in the shape of the first version.

Kept for the current Conferences page. New code uses ``/api/conferences``; see
``crud/presentations.py`` for how the two relate.
"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from crud import articles as crud_articles
from crud import conferences as crud_conferences
from crud import presentations as crud_presentations
from database import get_db
from models import ConferenceSession
from schemas import (
    PresentationCreateRequest,
    PresentationCreateResponse,
    PresentationResponse,
    PresentationUpdateRequest,
    PresentationUpdateResponse,
    ScheduleResponse,
    UpcomingScheduleResponse,
)
from services import clock, conference_access
from services.caller import CHIEF, request_caller

router = APIRouter()


def _require_article(db: Session, article_id: str | None) -> None:
    if article_id and not crud_articles.get_article(db, article_id):
        raise HTTPException(status_code=404, detail="Article not found")


def _get(db: Session, session_id: str) -> ConferenceSession:
    row = crud_presentations.get_presentation(db, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Presentation not found")
    return row


def _response(row: ConferenceSession) -> PresentationResponse:
    article = row.articles[0] if row.article_links else None
    return PresentationResponse(
        id=row.id,
        article_id=article.id if article else None,
        article_title=article.title if article else None,
        fellow_name=crud_conferences.presenter_names(row),
        date=row.date,
        assigned_at=row.created_at,
        swapped_at=row.updated_at,
        series_name=row.series.name,
    )


@router.get("", response_model=ScheduleResponse)
def get_schedule(
    year: int = Query(..., ge=2000, le=2100),
    db: Session = Depends(get_db),
):
    rows = crud_presentations.list_presentations_in_range(
        db, date(year, 1, 1), date(year, 12, 31))
    return ScheduleResponse(
        year=year,
        presentations=[_response(row) for row in rows],
        unassigned_dates=crud_presentations.get_unassigned_dates(db, year),
    )


@router.get("/upcoming", response_model=UpcomingScheduleResponse)
def get_upcoming(db: Session = Depends(get_db)):
    rows = crud_presentations.list_presentations_in_range(db, clock.today(), None)[:3]
    return UpcomingScheduleResponse(
        upcoming=[_response(row) for row in rows], next_3_presentations=len(rows))


@router.post("", response_model=PresentationCreateResponse, status_code=201)
def create_presentation(
    body: PresentationCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    _require_article(db, body.article_id)
    fields = {"date", "presenters"} | ({"article_ids"} if body.article_id else set())
    caller = request_caller(request)
    # A refused trainee must not leave a new conference behind.
    series = crud_presentations.series_for(
        db, crud_presentations.CLUB, create=caller.role == CHIEF)
    free = crud_presentations.open_session(db, series, body.date) if series else None
    conference_access.require(caller, series, fields, free)
    if series is not None and free is None:
        conference_access.require_room(caller, 1, crud_conferences.count_sessions(db, series))
    conference_access.require_presenting(
        caller, crud_conferences.presenter_ids(db, [{"name": body.fellow_name}]))
    row = crud_presentations.create_presentation(db, body.article_id, body.fellow_name, body.date)
    return PresentationCreateResponse(
        id=row.id,
        message="Presentation scheduled",
        article_id=row.articles[0].id if row.article_links else None,
        fellow_name=crud_conferences.presenter_names(row),
        date=row.date,
    )


@router.put("/{presentation_id}", response_model=PresentationUpdateResponse)
def update_presentation(
    presentation_id: str,
    body: PresentationUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    row = _get(db, presentation_id)
    # Only the article can be null: "to be decided".
    data = {
        key: value
        for key, value in body.model_dump(exclude_unset=True).items()
        if value is not None or key == "article_id"
    }
    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")
    _require_article(db, data.get("article_id"))
    conference_access.require(
        request_caller(request), row.series, crud_presentations.presentation_changes(row, data), row)
    previous = crud_conferences.presenter_names(row), row.date
    row = crud_presentations.update_presentation(db, row, data)
    return PresentationUpdateResponse(
        id=row.id,
        message="Presentation updated",
        swapped_at=row.updated_at or row.created_at,
        previous_fellow=previous[0],
        previous_date=previous[1],
    )


@router.delete("/{presentation_id}")
def delete_presentation(presentation_id: str, db: Session = Depends(get_db)):
    crud_conferences.delete_session(db, _get(db, presentation_id))
    return {"message": "Presentation removed"}
