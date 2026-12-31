"""The first version's words, "presentation" and "event", over conference sessions.

Nothing is stored here. ``/api/schedule`` and ``/api/events`` keep answering in
their old shape until the new screens replace the pages that use them; then this
file and both routers can go.

A session shows up in exactly one of the two lists: as a presentation when it is
a journal club session with a presenter and no topic of its own, which is all a
presentation ever had, and as an event otherwise.
"""

from datetime import date

from sqlalchemy.orm import Session

from crud import conferences as crud
from crud import settings as crud_settings
from crud.conferences import Refused
from models import Article, ConferenceSeries, ConferenceSession
from services import clock
from services.conference_templates import BY_KEY, with_words

CLUB = "journal_club"
NO_PRESENTER = "No presenter yet"

# Kinds of event that are a conference, by the template of its series. The other
# three (meeting, deadline, other) are entries without one.
_KIND_TEMPLATE = {"journal_club": CLUB, "mm": "mm", "didactic": "didactic",
                  "board_review": "board_review"}
_TEMPLATE_KIND = {**{template: kind for kind, template in _KIND_TEMPLATE.items()},
                  "radiology": "didactic", "pathology": "didactic", "grand_rounds": "didactic",
                  "research_meeting": "meeting"}


def kind_of(row: ConferenceSession) -> str:
    return _TEMPLATE_KIND.get(row.series.template, "other") if row.series else row.kind


def series_for(db: Session, kind: str, create: bool = True) -> ConferenceSeries | None:
    """The series events of this kind go to; made on first use, like any other."""
    template = _KIND_TEMPLATE.get(kind)
    if template is None:
        return None
    rows = [row for row in crud.list_series(db) if row.template == template]
    active = sorted((row for row in rows if not row.archived), key=lambda row: row.created_at)
    if active:
        return active[0]
    if rows:
        raise Refused(409, f"{rows[0].name} is archived")
    if not create:
        return None
    preset = {name: value for name, value
              in with_words(BY_KEY[template], crud_settings.trainee_words(db)).items()
              if name != "key"}
    return crud.create_series(
        db, {**preset, "template": template, "recurrence": "none"}, [], clock.today())[0]


# ── Presentations ─────────────────────────────────────
def is_presentation(row: ConferenceSession) -> bool:
    return bool(row.series and row.series.template == CLUB and row.presenters and not row.title)


def list_presentations_in_range(db: Session, start: date | None,
                                end: date | None) -> list[ConferenceSession]:
    return [row for row in crud.list_sessions(db, start, end) if is_presentation(row)]


def list_events(db: Session, start: date | None = None,
                end: date | None = None) -> list[ConferenceSession]:
    return [row for row in crud.list_sessions(db, start, end) if not is_presentation(row)]


def get_unassigned_dates(db: Session, year: int) -> list[str]:
    """Journal club dates of that year that nobody presents on yet."""
    rows = crud.list_sessions(db, date(year, 1, 1), date(year, 12, 31))
    return [row.date.isoformat() for row in rows
            if row.series and row.series.template == CLUB and not row.presenters]


def get_presentation(db: Session, session_id: str) -> ConferenceSession | None:
    row = db.get(ConferenceSession, session_id)
    return row if row and row.series and row.series.template == CLUB else None


def open_session(db: Session, series: ConferenceSeries, day: date) -> ConferenceSession | None:
    return next((row for row in crud.list_sessions(db, day, day, series_id=series.id)
                 if crud.is_open(row)), None)


def _refuse_double_booking(db: Session, series: ConferenceSeries, day: date, name: str,
                           own_id: str | None = None) -> None:
    for row in crud.list_sessions(db, day, day, series_id=series.id):
        if row.id != own_id and any(p.display_name == name for p in row.presenters):
            raise Refused(409, f"Date {day} is already assigned to {name}")


def create_presentation(db: Session, article_id: str | None, fellow_name: str,
                        day: date | str) -> ConferenceSession:
    """One presenter on one date; takes the open session of that date if there is one."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    series = series_for(db, CLUB)
    presenter = crud.presenter_named(fellow_name, crud.people_by_name(db))
    _refuse_double_booking(db, series, day, presenter.display_name)
    free = open_session(db, series, day)
    if free:
        before = crud.session_facts(free)
        free.presenters = [presenter]
        if article_id:
            crud.set_articles(db, free, [article_id])
        return crud.save_session(db, free, before)
    row = crud.new_session(series, day)
    row.presenters = [presenter]
    if article_id:
        crud.set_articles(db, row, [article_id])
    db.add(row)
    return crud.save_session(db, row)


def presentation_changes(row: ConferenceSession, data: dict) -> set[str]:
    """Which session fields the old edit form really changes; it always sends all of them."""
    current = {"article_id": row.articles[0].id if row.article_links else None,
               "fellow_name": crud.presenter_names(row), "date": row.date}
    names = {"article_id": "article_ids", "fellow_name": "presenters", "date": "date"}
    return {names[name] for name, value in data.items() if value != current[name]}


def update_presentation(db: Session, row: ConferenceSession, data: dict) -> ConferenceSession:
    changed = presentation_changes(row, data)
    before = crud.session_facts(row)
    if changed & {"presenters", "date"}:
        for name in ([data["fellow_name"]] if "presenters" in changed
                     else [p.display_name for p in row.presenters]):
            _refuse_double_booking(db, row.series, data.get("date", row.date), name, row.id)
    if "article_ids" in changed:
        crud.set_articles(db, row, [data["article_id"]] if data["article_id"] else [])
    if "presenters" in changed:
        entry = crud.presenter_named(data["fellow_name"], crud.people_by_name(db))
        kept = [p for p in row.presenters if p.fellow_id and p.fellow_id == entry.fellow_id]
        row.presenters = kept or [entry]
    if "date" in changed:
        row.date = data["date"]
    return crud.save_session(db, row, before)


# ── Articles ──────────────────────────────────────────
def history(article: Article) -> list[dict]:
    """When and by whom an article was, or will be, presented."""
    return [{
        "id": row.id,
        "fellow_name": crud.presenter_names(row) or NO_PRESENTER,
        "date": row.date,
        "assigned_at": row.created_at,
        "swapped_at": row.updated_at,
        "series_name": row.series.name if row.series else None,
    } for row in article.conference_sessions if row.status == crud.SCHEDULED]
