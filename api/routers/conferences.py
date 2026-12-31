"""Conference series and sessions (prefix /api/conferences).

Reading is open to everyone signed in. Two session writes are open to trainees
too, field by field: see ``services/conference_access.py``. The rest is for the
chief. ``crud.conferences.Refused`` becomes its HTTP status in ``main.py``.
"""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from crud import call as crud_call
from crud import conference_push, conferences
from crud import settings as crud_settings
from crud.requests import approved_unavailable
from database import get_db
from models import ConferenceSeries, ConferenceSession, Fellow
from routers.events import check_range, default_range
from schemas import (
    CallDate,
    ConferenceAbsorbed,
    ConferenceArticleResponse,
    ConferenceAssignRequest,
    ConferenceFromHereRequest,
    ConferenceHolidayFlag,
    ConferenceKept,
    ConferenceLinkResponse,
    ConferenceMove,
    ConferencePresenterResponse,
    ConferencePushAppliedResponse,
    ConferencePushListResponse,
    ConferencePushPlanResponse,
    ConferencePushRequest,
    ConferencePushResponse,
    ConferenceSeriesChangeResponse,
    ConferenceSeriesCreateRequest,
    ConferenceSeriesListResponse,
    ConferenceSeriesResponse,
    ConferenceSeriesUpdateRequest,
    ConferenceSessionCreateRequest,
    ConferenceSessionCreateResponse,
    ConferenceSessionListResponse,
    ConferenceSessionResponse,
    ConferenceSessionUpdateRequest,
    ConferenceSuggestion,
    ConferenceSuggestRequest,
    ConferenceSuggestResponse,
    ConferenceTallyResponse,
    ConferenceTallyRow,
    ConferenceTemplateListResponse,
)
from services import call_logic, clock, conference_access
from services.caller import CHIEF, Caller, request_caller
from services.conference_templates import BY_KEY, TEMPLATES, with_words

router = APIRouter()

# Fields where null means "leave it empty"; for all others it is refused.
_CLEARABLE_SERIES = {"description", "start_time", "location", "weekday", "month_week",
                     "start_date", "end_date"}
_CLEARABLE_SESSION = {"start_time", "location", "title", "note", "series_id"}


def _given(body, clearable: set[str], leave_out: set[str] = frozenset()) -> dict:
    values = body.model_dump(exclude_unset=True, exclude=set(leave_out))
    for name, value in values.items():
        if value is None and name not in clearable:
            raise HTTPException(status_code=422, detail=f"'{name}' cannot be null")
    return values


# ── Responses ─────────────────────────────────────────
class _View:
    """Turns rows into responses; loads holidays and time off once per request."""

    def __init__(self, db: Session, caller: Caller, days: list[date]) -> None:
        self.caller = caller
        self.holidays = crud_call.holiday_names(db)
        self.away = approved_unavailable(db, min(days), max(days)) if days else set()

    def session(self, row: ConferenceSession) -> ConferenceSessionResponse:
        series = row.series
        places = series.presenters_per_session if series else 0
        chief_only = ["start_time", "location", "note", "status", "series_id", "kind"]
        editable = conference_access.editable_fields(self.caller, series, row)
        if series and not series.articles_enabled and not row.article_links:
            editable -= {"article_ids"}  # allowed, but there is nothing to change
        return ConferenceSessionResponse(
            id=row.id,
            series_id=row.series_id,
            series_name=series.name if series else None,
            color=series.color if series else None,
            kind=row.kind,
            date=row.date,
            rule_date=row.slot_date,
            start_time=row.start_time,
            location=row.location,
            title=row.title,
            display_title=conferences.display_title(row),
            note=row.note,
            status=row.status,
            holiday=self.holidays.get(row.date),
            presenters=[ConferencePresenterResponse(
                fellow_id=p.fellow_id, name=p.display_name,
                role=p.fellow.role if p.fellow else None,
                on_time_off=(p.fellow_id, row.date) in self.away) for p in row.presenters],
            open_places=max(0, places - len(row.presenters)),
            links=[ConferenceLinkResponse(title=link.title, url=link.url) for link in row.links],
            articles=[ConferenceArticleResponse(id=a.id, title=a.title, doi=a.doi, pdf_url=a.pdf_url)
                      for a in row.articles],
            can_edit=sorted(editable) + (chief_only if self.caller.role == CHIEF else []),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def move(self, row: ConferenceSession, old, new) -> ConferenceMove:
        """``old`` and ``new``: (date, start time, location); ``new`` may be None."""
        day = new[0] if new else None
        return ConferenceMove(
            session_id=row.id,
            title=conferences.display_title(row),
            presenters=[p.display_name for p in row.presenters],
            from_date=old[0], to_date=day,
            from_start_time=old[1], to_start_time=new[1] if new else None,
            from_location=old[2], to_location=new[2] if new else None,
            holiday=self.holidays.get(day),
            on_time_off=[p.display_name for p in row.presenters if (p.fellow_id, day) in self.away])


def _view(db: Session, request: Request, days: list[date]) -> _View:
    return _View(db, request_caller(request), days)


def _sessions(db: Session, request: Request, rows) -> list[ConferenceSessionResponse]:
    view = _view(db, request, [row.date for row in rows])
    return [view.session(row) for row in rows]


def _kept(row: ConferenceSession) -> ConferenceKept:
    return ConferenceKept(session_id=row.id, title=conferences.display_title(row), date=row.date,
                          presenters=[p.display_name for p in row.presenters])


def _series_responses(db: Session, rows: list[ConferenceSeries]) -> list[ConferenceSeriesResponse]:
    today = clock.today()
    scheduled = (db.query(ConferenceSession.series_id)
                 .filter(ConferenceSession.status == conferences.SCHEDULED)
                 .group_by(ConferenceSession.series_id))
    counts = dict(scheduled.add_columns(func.count()).all())
    upcoming = dict(scheduled.filter(ConferenceSession.date >= today)
                    .add_columns(func.min(ConferenceSession.date)).all())
    names = ConferenceSeriesResponse.model_fields.keys() - {
        "eligible_levels", "session_count", "next_date"}
    return [ConferenceSeriesResponse(
        **{name: getattr(row, name) for name in names},
        eligible_levels=conferences.levels_of(row),
        session_count=counts.get(row.id, 0),
        next_date=upcoming.get(row.id)) for row in rows]


def _change_response(db: Session, request: Request, series: ConferenceSeries,
                     change: conferences.Change, preview: bool) -> ConferenceSeriesChangeResponse:
    today = clock.today()
    upcoming = conferences.list_sessions(db, today, series_id=series.id)
    view = _view(db, request, [row.date for row, _ in change.moved])
    return ConferenceSeriesChangeResponse(
        preview=preview,
        series=_series_responses(db, [series])[0],
        created=[row.date for row in change.created],
        moved=[view.move(row, (old, row.start_time, row.location),
                         (row.date, row.start_time, row.location)) for row, old in change.moved],
        updated=len(change.updated),
        removed=change.removed,
        kept=[_kept(row) for row in change.kept],
        holidays=[ConferenceHolidayFlag(session_id=row.id, date=row.date,
                                        name=view.holidays[row.date])
                  for row in upcoming if row.date in view.holidays],
    )


# ── Series ────────────────────────────────────────────
@router.get("/templates", response_model=ConferenceTemplateListResponse)
def list_templates(db: Session = Depends(get_db)):
    words = crud_settings.trainee_words(db)
    return {"templates": [with_words(template, words) for template in TEMPLATES]}


@router.get("/series", response_model=ConferenceSeriesListResponse)
def list_series(include_archived: bool = False, db: Session = Depends(get_db)):
    return ConferenceSeriesListResponse(
        series=_series_responses(db, conferences.list_series(db, include_archived)))


@router.post("/series", response_model=ConferenceSeriesChangeResponse, status_code=201)
def create_series(body: ConferenceSeriesCreateRequest, request: Request,
                  db: Session = Depends(get_db)):
    words = crud_settings.trainee_words(db)
    preset = {name: value for name, value
              in with_words(BY_KEY[body.template], words).items() if name != "key"}
    values = {**preset, **{name: value for name, value in body.model_dump(
        exclude={"dates"}).items() if value is not None}}
    if body.recurrence is None and body.start_date is None:
        values["recurrence"] = "none"  # the template's rhythm needs a start
    series, change = conferences.create_series(db, values, body.dates, clock.today())
    return _change_response(db, request, series, change, preview=False)


@router.get("/series/{series_id}", response_model=ConferenceSeriesResponse)
def get_series(series_id: str, db: Session = Depends(get_db)):
    return _series_responses(db, [conferences.get_series(db, series_id)])[0]


@router.put("/series/{series_id}", response_model=ConferenceSeriesChangeResponse)
def update_series(series_id: str, body: ConferenceSeriesUpdateRequest, request: Request,
                  db: Session = Depends(get_db)):
    series = conferences.get_series(db, series_id)
    changes = _given(body, _CLEARABLE_SERIES, {"apply_from", "preview"})
    if not changes:
        raise HTTPException(status_code=400, detail="No fields to update")
    today = clock.today()
    change, before = conferences.update_series(
        db, series, changes, first=body.apply_from or today, today=today)
    return _show_or_save(db, request, series, change, before, body.preview)


def _show_or_save(db: Session, request: Request, series: ConferenceSeries,
                  change: conferences.Change, before: dict,
                  preview: bool) -> ConferenceSeriesChangeResponse:
    response = _change_response(db, request, series, change, preview)
    if preview:
        db.rollback()
    else:
        conferences.finish_change(db, series, change, before)
    return response


@router.delete("/series/{series_id}")
def delete_series(series_id: str, db: Session = Depends(get_db)):
    conferences.delete_series(db, conferences.get_series(db, series_id))
    return {"message": "Conference deleted"}


# ── Sessions ──────────────────────────────────────────
@router.get("/sessions", response_model=ConferenceSessionListResponse)
def list_sessions(
    request: Request,
    start: CallDate | None = None,
    end: CallDate | None = None,
    series_id: str | None = None,
    presenter_id: str | None = None,
    include_archived: bool = False,
    include_cancelled: bool = True,
    db: Session = Depends(get_db),
):
    check_range(start, end)
    rows = conferences.list_sessions(
        db, start, end, series_id=series_id, presenter_id=presenter_id,
        archived=include_archived, cancelled=include_cancelled)
    return ConferenceSessionListResponse(sessions=_sessions(db, request, rows))


@router.post("/sessions", response_model=ConferenceSessionCreateResponse, status_code=201)
def create_sessions(body: ConferenceSessionCreateRequest, request: Request,
                    db: Session = Depends(get_db)):
    values = body.model_dump(exclude_unset=True, exclude={"series_id", "kind", "dates", "same_day"})
    series = db.get(ConferenceSeries, body.series_id) if body.series_id else None
    # Refused before a 404, so that a trainee learns nothing about ids.
    caller = request_caller(request)
    conference_access.require(caller, series, {"date", *values})
    if series is not None:
        conference_access.require_room(
            caller, len(set(body.dates)), conferences.count_sessions(db, series))
    conference_access.require_presenting(
        caller, conferences.presenter_ids(db, values.get("presenters", [])))
    if body.series_id and series is None:
        raise HTTPException(status_code=404, detail="Conference not found")
    created, left_out = conferences.create_sessions(
        db, series, body.dates, values, kind=body.kind, same_day=body.same_day)
    return ConferenceSessionCreateResponse(
        sessions=_sessions(db, request, created), left_out=left_out)


@router.get("/sessions/{session_id}", response_model=ConferenceSessionResponse)
def get_session(session_id: str, request: Request, db: Session = Depends(get_db)):
    return _sessions(db, request, [conferences.get_session(db, session_id)])[0]


@router.put("/sessions/{session_id}", response_model=ConferenceSessionResponse)
def update_session(session_id: str, body: ConferenceSessionUpdateRequest, request: Request,
                   db: Session = Depends(get_db)):
    """This one session only: move, cancel, restore, fill in."""
    row = conferences.get_session(db, session_id)
    changes = _given(body, _CLEARABLE_SESSION)
    if not changes:
        raise HTTPException(status_code=400, detail="No fields to update")
    conference_access.require(request_caller(request), row.series, changes, row)
    return _sessions(db, request, [conferences.update_session(db, row, changes)])[0]


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str, db: Session = Depends(get_db)):
    conferences.delete_session(db, conferences.get_session(db, session_id))
    return {"message": "Session deleted"}


@router.post("/sessions/{session_id}/from-here", response_model=ConferenceSeriesChangeResponse)
def change_from_here(session_id: str, body: ConferenceFromHereRequest, request: Request,
                     db: Session = Depends(get_db)):
    """This session and all later ones: another weekday, time or place."""
    row = conferences.get_session(db, session_id)
    changes = _given(body, {"start_time", "location"}, {"preview"})
    if not changes:
        raise HTTPException(status_code=400, detail="No fields to update")
    change, before = conferences.change_from_here(db, row, changes, clock.today())
    return _show_or_save(db, request, row.series, change, before, body.preview)


# ── Push back ─────────────────────────────────────────
@router.post("/sessions/{session_id}/push-back/preview", response_model=ConferencePushPlanResponse)
def preview_push(session_id: str, body: ConferencePushRequest, request: Request,
                 db: Session = Depends(get_db)):
    row = conferences.get_session(db, session_id)
    plan = conference_push.plan(db, row, body.new_date, body.extra_date)
    view = _view(db, request, [place.date for _, place in plan.moves if place])
    absorbed = plan.absorbed
    last = plan.moves[-1][1] if plan.moves else None
    return ConferencePushPlanResponse(
        plan_id=plan.plan_id,
        pushes_others=plan.pushes,
        cancelled_date=row.date if plan.new_date is None else None,
        freed_date=row.date if plan.new_date is not None else None,
        moves=[view.move(mover, (mover.date, mover.start_time, mover.location),
                         place and (place.date, place.start_time, place.location))
               for mover, place in plan.moves],
        absorbed=ConferenceAbsorbed(session_id=absorbed.id, date=absorbed.date, note=absorbed.note,
                                    links=len(absorbed.links)) if absorbed else None,
        added_date=last.date if plan.pushes and absorbed is None and last else None,
        needs_date=plan.needs_date,
    )


def _previewed(db: Session, row: ConferenceSession, body: ConferencePushRequest,
               plan: conference_push.Plan) -> set[str]:
    """The previews this plan carries out. One that asked for a date for the last
    talk is still the same plan once that date is given."""
    known = {plan.plan_id}
    if body.extra_date:
        without = conference_push.plan(db, row, body.new_date)
        if without.needs_date:
            known.add(without.plan_id)
    return known


@router.post("/sessions/{session_id}/push-back", response_model=ConferencePushAppliedResponse)
def push_back(session_id: str, body: ConferencePushRequest, request: Request,
              db: Session = Depends(get_db)):
    row = conferences.get_session(db, session_id)
    plan = conference_push.plan(db, row, body.new_date, body.extra_date)
    if body.plan_id and body.plan_id not in _previewed(db, row, body, plan):
        raise HTTPException(status_code=409,
                            detail="The schedule changed since the preview. Preview again")
    push, cancelled = conference_push.apply(db, plan)
    return ConferencePushAppliedResponse(
        push=ConferencePushResponse.model_validate(push, from_attributes=True) if push else None,
        cancelled_session_id=cancelled.id if cancelled else None,
        sessions=_sessions(db, request, [mover for mover, _ in plan.moves]))


@router.get("/series/{series_id}/push-backs", response_model=ConferencePushListResponse)
def list_pushes(series_id: str, db: Session = Depends(get_db)):
    conferences.get_series(db, series_id)
    return ConferencePushListResponse(pushes=[
        ConferencePushResponse.model_validate(push, from_attributes=True)
        for push in conference_push.list_pushes(db, series_id)])


@router.post("/push-backs/{push_id}/undo", response_model=ConferencePushResponse)
def undo_push(push_id: str, db: Session = Depends(get_db)):
    return ConferencePushResponse.model_validate(
        conference_push.undo(db, push_id), from_attributes=True)


# ── Whose turn ────────────────────────────────────────
@router.post("/series/{series_id}/suggest", response_model=ConferenceSuggestResponse)
def suggest_presenters(series_id: str, body: ConferenceSuggestRequest,
                       db: Session = Depends(get_db)):
    """A proposal for every free place; nothing is saved."""
    series = conferences.get_series(db, series_id)
    start = body.start or clock.today()
    end = body.end or max(call_logic.academic_year(start)[1], start + timedelta(days=90))
    check_range(start, end)
    picks, short = conferences.suggest_presenters(db, series, start, end)
    names = dict(db.query(Fellow.id, Fellow.name).all())
    holidays = crud_call.holiday_names(db)
    days = {row.id: row.date for row in conferences.list_sessions(
        db, start, end, series_id=series.id)}
    return ConferenceSuggestResponse(
        start=start, end=end,
        suggestions=[ConferenceSuggestion(
            session_id=pick.session_id, date=days[pick.session_id], fellow_id=pick.person_id,
            name=names[pick.person_id], turns_this_year=pick.turns_this_year,
            last_turn=pick.last_turn, holiday=holidays.get(days[pick.session_id]))
            for pick in picks],
        still_open=[_kept(row) for row in short])


@router.post("/series/{series_id}/suggest/apply", response_model=ConferenceSessionListResponse)
def apply_suggestions(series_id: str, body: ConferenceAssignRequest, request: Request,
                      db: Session = Depends(get_db)):
    series = conferences.get_series(db, series_id)
    rows = conferences.apply_presenters(
        db, series, [(item.session_id, item.fellow_id) for item in body.assignments])
    return ConferenceSessionListResponse(sessions=_sessions(db, request, rows))


@router.get("/tally", response_model=ConferenceTallyResponse)
def tally(
    series_id: str | None = None,
    start: CallDate | None = None,
    end: CallDate | None = None,
    db: Session = Depends(get_db),
):
    """Who has presented how often; the academic year unless a range is given."""
    start, end = default_range(start, end)
    series = conferences.get_series(db, series_id) if series_id else None
    rows, others = conferences.tally(db, series, start, end, clock.today())
    return ConferenceTallyResponse(
        start=start, end=end, series_id=series_id,
        rows=[ConferenceTallyRow(**row) for row in rows],
        others=[ConferenceTallyRow(**row) for row in others])
