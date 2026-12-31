"""Conference series and their sessions.

The sessions are the truth; a series' rule only proposes dates. Two things keep
what people did by hand safe from the rule: ``slot_date`` (a moved or cancelled
session still occupies its rule date) and ``skipped_dates`` (a deleted one is
not made again). Pushing back is in ``crud/conference_push.py``.
"""

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from models import (
    Article,
    ConferenceArticle,
    ConferenceLink,
    ConferencePresenter,
    ConferenceSeries,
    ConferenceSession,
    Fellow,
)
from services import conference_fairness, people
from services.audit import _serialize, record_change
from services.call_logic import name_key
from services.conference_dates import (
    LAST,
    MONTHLY,
    NONE,
    Rule,
    aligned_start,
    is_last_of_month,
    month_week_of,
    occurrences,
    pair_slots,
    period_of,
)

SCHEDULED, CANCELLED = "scheduled", "cancelled"
RULE_FIELDS = ("recurrence", "interval_weeks", "weekday", "month_week", "start_date", "end_date")
DEFAULT_FIELDS = ("start_time", "location")  # sessions take these over from the series

# Sessions exist this far ahead. They are topped up a few times a year, not
# every day, so that the change log stays readable.
HORIZON_DAYS = 365
TOP_UP_BELOW_DAYS = 275
MAX_SESSIONS = 600
MAX_PRESENTER_NAME = 100


class Refused(Exception):
    """A change that is not possible, with the HTTP status that says why."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


# ── Reading ───────────────────────────────────────────
def rule_of(series: ConferenceSeries) -> Rule:
    return Rule(series.recurrence, series.start_date, series.end_date, series.interval_weeks,
                series.weekday, series.month_week)


def levels_of(series: ConferenceSeries) -> list[int]:
    return json.loads(series.eligible_levels or "[]")


def skipped_of(series: ConferenceSeries) -> set[date]:
    return {date.fromisoformat(day) for day in json.loads(series.skipped_dates or "[]")}


def set_skipped(series: ConferenceSeries, days: set[date]) -> None:
    series.skipped_dates = json.dumps(sorted(day.isoformat() for day in days))


def is_open(row: ConferenceSession) -> bool:
    """Nobody presents and there is no topic yet."""
    return not (row.presenters or row.title or row.article_links)


def has_content(row: ConferenceSession) -> bool:
    return not is_open(row) or bool(row.note or row.links)


def presenter_names(row: ConferenceSession) -> str:
    return ", ".join(p.display_name for p in row.presenters)


def display_title(row: ConferenceSession) -> str:
    if row.title:
        return row.title
    if row.article_links:
        return row.articles[0].title
    return row.series.name if row.series else "Untitled"


def list_series(db: Session, include_archived: bool = True) -> list[ConferenceSeries]:
    query = db.query(ConferenceSeries)
    if not include_archived:
        query = query.filter(ConferenceSeries.archived.is_(False))
    return sorted(query, key=lambda row: row.name.casefold())


def get_series(db: Session, series_id: str) -> ConferenceSeries:
    row = db.get(ConferenceSeries, series_id)
    if row is None:
        raise Refused(404, "Conference not found")
    return row


def count_sessions(db: Session, series: ConferenceSeries) -> int:
    return db.query(ConferenceSession.id).filter(ConferenceSession.series_id == series.id).count()


def get_session(db: Session, session_id: str) -> ConferenceSession:
    row = db.get(ConferenceSession, session_id)
    if row is None:
        raise Refused(404, "Session not found")
    return row


def list_sessions(db: Session, start: date | None = None, end: date | None = None, *,
                  series_id: str | None = None, presenter_id: str | None = None,
                  archived: bool = False, cancelled: bool = False) -> list[ConferenceSession]:
    """By date; all-day entries lead their day. Archived series only when asked for."""
    query = db.query(ConferenceSession)
    if start:
        query = query.filter(ConferenceSession.date >= start)
    if end:
        query = query.filter(ConferenceSession.date <= end)
    if series_id:
        query = query.filter(ConferenceSession.series_id == series_id)
    elif not archived:
        query = query.outerjoin(ConferenceSeries).filter(
            or_(ConferenceSession.series_id.is_(None), ConferenceSeries.archived.is_(False)))
    if presenter_id:
        query = query.filter(ConferenceSession.presenters.any(
            ConferencePresenter.fellow_id == presenter_id))
    if not cancelled:
        query = query.filter(ConferenceSession.status == SCHEDULED)
    return query.order_by(ConferenceSession.date, ConferenceSession.start_time,
                          ConferenceSession.created_at, ConferenceSession.id).all()


# ── Change log ────────────────────────────────────────
def presenter_facts(row: ConferenceSession) -> list[dict]:
    """Presenters as ``set_presenters`` takes them, and as the change log keeps them."""
    return [{"fellow_id": p.fellow_id} if p.fellow_id else {"name": p.name}
            for p in row.presenters]


def session_facts(row: ConferenceSession) -> dict:
    """What the change log keeps of a session. People by id, as everywhere there."""
    return {
        "id": row.id,
        "series_id": row.series_id,
        "conference": row.series.name if row.series else None,
        "kind": row.kind,
        "date": row.date.isoformat(),
        "start_time": row.start_time.isoformat() if row.start_time else None,
        "location": row.location,
        "title": row.title,
        "note": row.note,
        "status": row.status,
        "presenters": presenter_facts(row),
        "links": [{"title": link.title, "url": link.url} for link in row.links],
        "articles": [article.title for article in row.articles],
    }


def series_facts(series: ConferenceSeries) -> dict:
    facts = _serialize(series)
    facts.pop("generated_through")
    facts["eligible_levels"] = levels_of(series)
    facts["skipped_dates"] = json.loads(series.skipped_dates)
    return facts


# ── Rules and dates ───────────────────────────────────
def complete_rule(values: dict) -> dict:
    """The rule fields with what follows from the others filled in."""
    values = {name: values.get(name) for name in RULE_FIELDS}
    start, end = values["start_date"], values["end_date"]
    if start and end and end < start:
        raise Refused(422, "The end date is before the start date")
    if values["recurrence"] == NONE:
        return {**values, "interval_weeks": 1, "weekday": None, "month_week": None}
    if start is None:
        raise Refused(422, "A repeating conference needs a start date")
    if values["weekday"] is None:
        values["weekday"] = start.weekday()
    if values["recurrence"] == MONTHLY:
        values["interval_weeks"] = 1
        values["month_week"] = values["month_week"] or month_week_of(start)
    else:
        values["month_week"] = None
    return values


def _horizon(series: ConferenceSeries, today: date) -> date:
    return max(today, series.start_date or today) + timedelta(days=HORIZON_DAYS)


@dataclass
class Change:
    """What a change to a series did to its sessions."""

    created: list = field(default_factory=list)
    moved: list = field(default_factory=list)  # (session, old date)
    updated: list = field(default_factory=list)  # new time or place only
    removed: list = field(default_factory=list)  # dates; those sessions were empty
    kept: list = field(default_factory=list)  # filled in, but off the new rule

    def facts(self) -> dict:
        return {
            "sessions_added": len(self.created), "sessions_moved": len(self.moved),
            "sessions_updated": len(self.updated), "sessions_removed": len(self.removed),
            "sessions_kept": len(self.kept),
        }


def new_session(series: ConferenceSeries, day: date, slot: date | None = None,
                **fields) -> ConferenceSession:
    values = {"start_time": series.start_time, "location": series.location, **fields}
    return ConferenceSession(series=series, date=day, slot_date=slot, status=SCHEDULED, **values)


def _fill(db: Session, series: ConferenceSeries, first: date, last: date, change: Change) -> None:
    """Make the sessions the rule asks for and that nobody has dealt with yet."""
    rule = rule_of(series)
    if not rule.repeats:
        series.generated_through = None
        return
    days = occurrences(rule, first, last)
    if len(days) > MAX_SESSIONS:
        raise Refused(422, "That is too many sessions. Choose a later start date")
    rows = db.query(ConferenceSession).filter(ConferenceSession.series_id == series.id).all()
    taken = {row.slot_date for row in rows} | skipped_of(series)
    by_hand = {}
    for row in rows:
        if row.slot_date is None:
            by_hand.setdefault(row.date, row)
    for day in days:
        if day in taken:
            continue
        if day in by_hand:  # already there: from now on it stands for this date
            by_hand[day].slot_date = day
            continue
        row = new_session(series, day, day)
        db.add(row)
        change.created.append(row)
    series.generated_through = max(last, series.generated_through or last)
    db.flush()


def _untouched(series: ConferenceSeries, row: ConferenceSession, slot: date) -> bool:
    return (not has_content(row) and row.status == SCHEDULED and row.date == slot
            and all(getattr(row, name) == getattr(series, name) for name in DEFAULT_FIELDS))


def _reslot(db: Session, series: ConferenceSeries, old_rule: Rule, change: Change, *,
            old_first: date, new_first: date, last: date, in_order: bool = False) -> None:
    """Bring the sessions from ``old_first`` on in line with a changed rule.

    A session goes along to its new date. One that has none disappears if
    nobody touched it; otherwise it stays where it is, as a date of its own.
    The week or month the change falls into keeps one session: the old one if
    its new date is already past, none extra if the old date is.
    """
    rule = rule_of(series)
    look_back = new_first if in_order else new_first - timedelta(days=31)
    rows = (db.query(ConferenceSession)
            .filter(ConferenceSession.series_id == series.id,
                    ConferenceSession.slot_date >= old_first)
            .order_by(ConferenceSession.slot_date).all())
    slots = {row.id: row.slot_date for row in rows}
    new_days = occurrences(rule, look_back, last)
    pairs = pair_slots(old_rule, rule, occurrences(old_rule, old_first, last), new_days, in_order)
    for row in rows:  # free them all first: the dates are unique
        row.slot_date = None
    db.flush()
    skipped = {pairs.get(day, day) if day >= old_first else day for day in skipped_of(series)}
    if not rule.repeats:  # should a rule come back, it must not refill these
        skipped |= {slots[row.id] for row in rows if row.date != slots[row.id]}
    elif not in_order and rule.recurrence == old_rule.recurrence:
        had = {period_of(rule.recurrence, day)
               for day in occurrences(old_rule, look_back, old_first - timedelta(days=1))}
        skipped |= {day for day in new_days
                    if day >= new_first and day not in pairs.values()
                    and period_of(rule.recurrence, day) in had}
    set_skipped(series, skipped)
    now = datetime.utcnow()
    for row in rows:
        slot = slots[row.id]
        target = pairs.get(slot)
        if target is not None and target < new_first:
            row.slot_date = slot
        elif target is not None:
            if row.date == slot != target:
                row.date, row.updated_at = target, now
                change.moved.append((row, slot))
            row.slot_date = target
        elif rule.repeats and _untouched(series, row, slot):
            change.removed.append(slot)
            db.delete(row)
        elif rule.repeats:
            change.kept.append(row)
    db.flush()
    _fill(db, series, new_first, last, change)


def _pass_on_defaults(db: Session, series: ConferenceSeries, new: dict, first: date,
                      change: Change) -> None:
    """A new usual time or place, for every session from ``first`` that had the old one."""
    changed = {name: new[name] for name in DEFAULT_FIELDS
               if name in new and new[name] != getattr(series, name)}
    if not changed:
        return
    rows = db.query(ConferenceSession).filter(
        ConferenceSession.series_id == series.id, ConferenceSession.date >= first).all()
    for row in rows:
        hit = [name for name in changed if getattr(row, name) == getattr(series, name)]
        for name in hit:
            setattr(row, name, changed[name])
        if hit:
            change.updated.append(row)
    for name, value in changed.items():
        setattr(series, name, value)


# ── Series ────────────────────────────────────────────
def _check_name(db: Session, name: str, own_id: str | None = None) -> str:
    name = " ".join(name.split())
    if not name:
        raise Refused(422, "The name is empty")
    for row in db.query(ConferenceSeries):
        if row.id != own_id and row.name.casefold() == name.casefold():
            raise Refused(409, f"There already is a conference called {row.name}")
    return name


def create_series(db: Session, values: dict, dates: list[date],
                  today: date) -> tuple[ConferenceSeries, Change]:
    values = {**values, **complete_rule(values), "name": _check_name(db, values["name"])}
    values["eligible_levels"] = json.dumps(sorted(set(values.get("eligible_levels") or [])))
    series, change = ConferenceSeries(**values), Change()
    db.add(series)
    db.flush()
    for day in sorted(set(dates)):
        row = new_session(series, day)
        db.add(row)
        change.created.append(row)
    db.flush()
    _fill(db, series, series.start_date or today, _horizon(series, today), change)
    db.commit()
    record_change(db, "conference_series", "create",
                  after={**series_facts(series), **change.facts()})
    return series, change


def update_series(db: Session, series: ConferenceSeries, changes: dict, *, first: date,
                  today: date) -> tuple[Change, dict]:
    """Apply ``changes``; sessions before ``first`` stay as they are.

    Not committed: the caller either shows the result as a preview and rolls
    back, or calls ``finish_change``.
    """
    before, change = series_facts(series), Change()
    old_rule = rule_of(series)
    if "name" in changes:
        changes["name"] = _check_name(db, changes["name"], series.id)
    if "eligible_levels" in changes:
        changes["eligible_levels"] = json.dumps(sorted(set(changes["eligible_levels"])))
    rule = complete_rule({name: changes.get(name, getattr(series, name)) for name in RULE_FIELDS})
    _pass_on_defaults(db, series, changes, first, change)
    was_archived = series.archived
    for name, value in {**changes, **rule}.items():
        setattr(series, name, value)
    if "start_date" not in changes and (series.weekday, series.month_week) != (
            old_rule.weekday, old_rule.month_week):
        series.start_date = aligned_start(old_rule, rule_of(series))
    db.flush()
    if rule_of(series) != old_rule:
        _reslot(db, series, old_rule, change, old_first=first, new_first=first,
                last=max(_horizon(series, today), series.generated_through or today))
    elif was_archived and not series.archived:
        _fill(db, series, today, _horizon(series, today), change)
    db.flush()
    return change, before


def finish_change(db: Session, series: ConferenceSeries, change: Change, before: dict) -> None:
    db.commit()
    record_change(db, "conference_series", "update", entity_id=series.id, before=before,
                  after={**series_facts(series), **change.facts()})


def change_from_here(db: Session, row: ConferenceSession, changes: dict,
                     today: date) -> tuple[Change, dict]:
    """This session and all later ones: another day, time or place. Not committed."""
    series = row.series
    if series is None:
        raise Refused(422, "This entry does not belong to a conference")
    before, change = series_facts(series), Change()
    first, day = row.slot_date or row.date, changes.get("date")
    _pass_on_defaults(db, series, changes, first, change)
    for name in DEFAULT_FIELDS:
        if name in changes and getattr(row, name) != changes[name]:
            setattr(row, name, changes[name])
            if row not in change.updated:
                change.updated.append(row)
    if day and day != row.date:
        old_rule = rule_of(series)
        if not old_rule.repeats or row.slot_date is None:
            raise Refused(422, "This date was added by hand. Move it on its own")
        earlier = [slot for (slot,) in db.query(ConferenceSession.slot_date).filter(
            ConferenceSession.series_id == series.id, ConferenceSession.slot_date < first)]
        if earlier and day <= max(earlier):
            raise Refused(422, "Choose a date after the previous session")
        if series.end_date and day > series.end_date:
            raise Refused(422, "That is after the end date of this conference")
        if series.recurrence == MONTHLY:
            stays_last = series.month_week == LAST and is_last_of_month(day)
            series.month_week = LAST if stays_last else month_week_of(day)
        series.weekday, series.start_date = day.weekday(), day
        db.flush()
        was = row.date
        _reslot(db, series, old_rule, change, old_first=first, new_first=day,
                last=max(_horizon(series, today), series.generated_through or today),
                in_order=True)
        if row.date != day:  # it had been moved before
            row.date = day
            change.moved.append((row, was))
    db.flush()
    return change, before


def delete_series(db: Session, series: ConferenceSeries) -> None:
    """Only while it is empty; a conference with a history is archived instead."""
    rows = list_sessions(db, series_id=series.id, cancelled=True)
    if any(has_content(row) for row in rows):
        raise Refused(409, "Some sessions are filled in. Archive this conference instead")
    before = {**series_facts(series), "sessions_removed": len(rows)}
    series_id = series.id
    for row in rows:
        db.delete(row)
    db.flush()
    db.delete(series)
    db.commit()
    record_change(db, "conference_series", "delete", entity_id=series_id, before=before)


def top_up(db: Session, today: date) -> int:
    """Make the sessions that came within reach since last time."""
    total = 0
    for series in list_series(db, include_archived=False):
        through = series.generated_through
        if through is None or through >= today + timedelta(days=TOP_UP_BELOW_DAYS):
            continue
        change = Change()
        _fill(db, series, max(through + timedelta(days=1), today), _horizon(series, today), change)
        db.commit()
        if change.created:
            total += len(change.created)
            record_change(db, "conference_session", "create", after={
                "count": len(change.created), "conference": series.name,
                "from": change.created[0].date.isoformat(),
                "to": change.created[-1].date.isoformat()})
    return total


# ── What a session holds ──────────────────────────────
def people_by_name(db: Session) -> dict[str, list[Fellow]]:
    """The people list for ``person_named``. Read it once for many names: 20 names
    on 200 dates used to read it 4,000 times and hold up everybody."""
    known = {}
    for person in db.query(Fellow):
        known.setdefault(name_key(person.name), []).append(person)
    return known


def person_named(name: str, known: dict[str, list[Fellow]]) -> Fellow | None:
    """Whom a typed name means. Case and spaces do not matter; with two people of
    that name only the exact spelling decides."""
    found = known.get(name_key(name), [])
    exact = [person for person in found if person.name == name]
    return exact[0] if exact else found[0] if len(found) == 1 else None


def presenter_named(name: str, known: dict[str, list[Fellow]]) -> ConferencePresenter:
    """Somebody on the people list if the name is theirs, so that their turns
    count; otherwise just the name. Never adds anybody to the list."""
    person = person_named(name, known)
    if person:
        return ConferencePresenter(fellow_id=person.id, fellow=person)
    name = " ".join(name.split())
    if not name:
        raise Refused(422, "The presenter's name is empty")
    if len(name) > MAX_PRESENTER_NAME:
        raise Refused(422, f"A presenter's name can have at most {MAX_PRESENTER_NAME} characters")
    return ConferencePresenter(name=name)


def presenter_ids(db: Session, wanted: list[dict]) -> set[str]:
    """The people among ``wanted``, by id or by typed name."""
    names = [item["name"] for item in wanted if item.get("name")]
    known = people_by_name(db) if names else {}
    named = [person_named(name, known) for name in names]
    return {item["fellow_id"] for item in wanted if item.get("fellow_id")} | {
        person.id for person in named if person}


def set_presenters(db: Session, row: ConferenceSession, wanted: list[dict],
                   known: dict[str, list[Fellow]] | None = None) -> None:
    """``{"fellow_id": ...}`` for a person, ``{"name": ...}`` for anybody else.
    ``known``: ``people_by_name``, from a caller that sets many sessions."""
    if known is None and any(item.get("name") for item in wanted):
        known = people_by_name(db)
    by_id = {p.fellow_id: p for p in row.presenters if p.fellow_id}
    by_name = {name_key(p.name): p for p in row.presenters if not p.fellow_id}
    chosen = {item.get("fellow_id") for item in wanted}
    result = []
    for item in wanted:
        person_id, name = item.get("fellow_id"), item.get("name")
        entry = by_id.get(person_id) if person_id else by_name.get(name_key(name))
        if entry is not None and not person_id:
            # An older name may belong to somebody on the list by now.
            person = person_named(name, known)
            if person and person.id not in chosen and person.id not in by_id:
                entry = None
        if entry is None and person_id:
            person = db.get(Fellow, person_id)
            if person is None:
                raise Refused(404, "Person not found")
            if not person.active:
                raise Refused(422, f"{person.name} is inactive")
            entry = by_id[person_id] = ConferencePresenter(fellow_id=person.id, fellow=person)
        elif entry is None:
            entry = presenter_named(name, known)
            if entry.fellow_id:
                entry = by_id.setdefault(entry.fellow_id, entry)
            else:
                by_name[name_key(name)] = entry
        if entry in result:
            raise Refused(422, "The same presenter is listed twice")
        entry.position = len(result)
        result.append(entry)
    row.presenters = result


def set_links(row: ConferenceSession, wanted: list[dict]) -> None:
    row.links = [ConferenceLink(title=item["title"], url=item["url"], position=number)
                 for number, item in enumerate(wanted)]


def set_articles(db: Session, row: ConferenceSession, wanted: list[str]) -> None:
    there = {link.article_id: link for link in row.article_links}
    result = []
    for number, article_id in enumerate(dict.fromkeys(wanted)):
        link = there.get(article_id)
        if link is None:
            if row.series is not None and not row.series.articles_enabled:
                raise Refused(422, "This conference does not use library articles")
            article = db.get(Article, article_id)
            if article is None:
                raise Refused(404, "Article not found")
            link = ConferenceArticle(article_id=article.id, article=article)
        link.position = number
        result.append(link)
    row.article_links = result


def _set_contents(db: Session, row: ConferenceSession, values: dict,
                  known: dict[str, list[Fellow]] | None = None) -> None:
    for name in ("title", "note", "location"):
        if name in values:
            setattr(row, name, (values[name] or "").strip() or None)
    if "start_time" in values:
        row.start_time = values["start_time"]
    if "presenters" in values:
        set_presenters(db, row, values["presenters"], known)
    if "links" in values:
        set_links(row, values["links"])
    if "article_ids" in values:
        set_articles(db, row, values["article_ids"])


# ── Sessions ──────────────────────────────────────────
def create_sessions(db: Session, series: ConferenceSeries | None, dates: list[date], values: dict,
                    *, kind: str = "other", same_day: bool = False,
                    ) -> tuple[list[ConferenceSession], list[date]]:
    """Extra dates, whatever the rule. Returns the new sessions and the dates left out.

    A date this conference already has is left out unless ``same_day``.
    """
    present = set()
    if series is not None and not same_day:
        present = {row.date for row in list_sessions(db, series_id=series.id, cancelled=True)}
    created, left_out = [], []
    known = people_by_name(db) if values.get("presenters") else None
    for day in sorted(set(dates)):
        if day in present:
            left_out.append(day)
            continue
        if series is None:
            row = ConferenceSession(kind=kind, date=day, status=SCHEDULED)
        else:
            row = new_session(series, day)
            skipped = skipped_of(series)
            if day in skipped:  # a deleted rule date comes back
                row.slot_date = day
                set_skipped(series, skipped - {day})
        _set_contents(db, row, values, known)
        db.add(row)
        created.append(row)
    if not created:
        raise Refused(409, "This conference already has a session on that date")
    db.commit()
    if len(created) == 1:
        record_change(db, "conference_session", "create", after=session_facts(created[0]))
    else:
        record_change(db, "conference_session", "create", after={
            "count": len(created), "conference": series.name if series else None,
            "sessions": [session_facts(row) for row in created]})
    return created, left_out


def update_session(db: Session, row: ConferenceSession, changes: dict) -> ConferenceSession:
    """Change this one session. It keeps its place in the rule, wherever it moves."""
    before = session_facts(row)
    if "series_id" in changes and changes["series_id"] != row.series_id:
        if row.series is not None and row.slot_date:
            set_skipped(row.series, skipped_of(row.series) | {row.slot_date})
        row.slot_date = None
        row.series = get_series(db, changes["series_id"]) if changes["series_id"] else None
        row.kind = None if row.series else changes.get("kind") or "other"
    elif changes.get("kind"):
        if row.series_id:
            raise Refused(422, "Only an entry without a conference has a kind")
        row.kind = changes["kind"]
    for name in ("date", "status"):
        if name in changes:
            setattr(row, name, changes[name])
    _set_contents(db, row, changes)
    return save_session(db, row, before)


def save_session(db: Session, row: ConferenceSession,
                 before: dict | None = None) -> ConferenceSession:
    """Commit one session and log it. ``before`` is None for a new one."""
    db.flush()
    after = session_facts(row)
    if after != before:
        if before is not None:
            row.updated_at = datetime.utcnow()
        db.commit()
        record_change(db, "conference_session", "create" if before is None else "update",
                      entity_id=row.id, before=before, after=after)
    return row


def delete_session(db: Session, row: ConferenceSession) -> None:
    before, row_id = session_facts(row), row.id
    if row.series is not None and row.slot_date:
        set_skipped(row.series, skipped_of(row.series) | {row.slot_date})
    db.delete(row)
    db.commit()
    record_change(db, "conference_session", "delete", entity_id=row_id, before=before)


# ── Turns ─────────────────────────────────────────────
def _turns(db: Session, start: date | None = None, end: date | None = None):
    """``(presenter, session)`` for every session that takes or took place."""
    query = (db.query(ConferencePresenter, ConferenceSession)
             .join(ConferenceSession, ConferencePresenter.session_id == ConferenceSession.id)
             .filter(ConferenceSession.status == SCHEDULED))
    if start:
        query = query.filter(ConferenceSession.date >= start)
    if end:
        query = query.filter(ConferenceSession.date <= end)
    return query.order_by(ConferenceSession.date).all()


def trainees(db: Session) -> list[Fellow]:
    return sorted((person for person in db.query(Fellow).filter(Fellow.active.is_(True))
                   if people.is_trainee(person)), key=lambda person: person.name.casefold())


def tally(db: Session, series: ConferenceSeries | None, start: date, end: date,
          today: date) -> tuple[list[dict], list[dict]]:
    """Turns per active trainee, and separately of everyone else who presented."""
    levels = levels_of(series) if series else []
    rows = {}

    def entry(key, name, person):
        return rows.setdefault(key, {
            "fellow_id": person.id if person else None, "name": name, "presented": 0,
            "upcoming": 0, "total": 0, "last_date": None, "next_date": None, "by_series": {},
            "eligible": bool(person and person.active and people.is_trainee(person)
                             and people.has_level(person, levels, today))})

    listed = []
    for person in trainees(db):
        listed.append(person.id)
        entry(person.id, person.name, person)
    for presenter, session in _turns(db, start, end):
        if series is not None and session.series_id != series.id:
            continue
        row = entry(presenter.fellow_id or f"name:{name_key(presenter.name)}", presenter.display_name,
                    presenter.fellow)
        row["total"] += 1
        key = session.series_id or "none"
        row["by_series"][key] = row["by_series"].get(key, 0) + 1
        if session.date <= today:
            row["presented"] += 1
            row["last_date"] = session.date
        else:
            row["upcoming"] += 1
            row["next_date"] = row["next_date"] or session.date
    others = [row for key, row in rows.items() if key not in listed]
    return [rows[key] for key in listed], sorted(others, key=lambda row: row["name"].casefold())


def suggest_presenters(db: Session, series: ConferenceSeries, start: date,
                       end: date) -> tuple[list, list[ConferenceSession]]:
    """Picks for the free places from ``start`` to ``end``, and the sessions still short."""
    from crud.requests import approved_unavailable

    wanted = series.presenters_per_session
    rows = [row for row in list_sessions(db, start, end, series_id=series.id)
            if len(row.presenters) < wanted]
    away, levels = approved_unavailable(db, start, end), levels_of(series)
    pool = {person.id: person for person in trainees(db)}
    turns, overall = {}, {}
    for presenter, session in _turns(db):
        if presenter.fellow_id:
            overall.setdefault(presenter.fellow_id, []).append(session.date)
            if session.series_id == series.id:
                turns.setdefault(presenter.fellow_id, []).append(session.date)

    def available(person_id, day):
        return (person_id, day) not in away and people.has_level(pool[person_id], levels, day)

    slots = [conference_fairness.Slot(
        row.id, row.date, wanted - len(row.presenters),
        frozenset(p.fellow_id for p in row.presenters if p.fellow_id)) for row in rows]
    picks = conference_fairness.suggest(
        slots, [(person.id, person.name) for person in pool.values()], available, turns, overall)
    given = {}
    for pick in picks:
        given[pick.session_id] = given.get(pick.session_id, 0) + 1
    return picks, [row for row in rows if len(row.presenters) + given.get(row.id, 0) < wanted]


def apply_presenters(db: Session, series: ConferenceSeries,
                     assignments: list[tuple[str, str]]) -> list[ConferenceSession]:
    """Write a previewed list. Refused as a whole when a place was taken meanwhile."""
    from crud.requests import approved_unavailable

    per_session = {}
    for session_id, person_id in assignments:
        per_session.setdefault(session_id, []).append(person_id)
    changed = []
    for session_id, person_ids in per_session.items():
        row = db.get(ConferenceSession, session_id)
        if row is None or row.series_id != series.id:
            raise Refused(404, "Session not found in this conference")
        if (row.status != SCHEDULED
                or len(row.presenters) + len(person_ids) > series.presenters_per_session):
            raise Refused(409, f"The session on {row.date} was changed meanwhile. Preview again")
        away = approved_unavailable(db, row.date, row.date)
        for person_id in person_ids:
            if (person_id, row.date) in away:
                raise Refused(409, f"A presenter is on time off on {row.date}. Preview again")
        set_presenters(db, row, presenter_facts(row) + [{"fellow_id": person_id}
                                                        for person_id in person_ids])
        row.updated_at = datetime.utcnow()
        changed.append(row)
    db.commit()
    record_change(db, "conference_session", "update", entity_id=series.id, after={
        "conference": series.name, "presenters_assigned": len(assignments),
        "sessions": [{"date": row.date.isoformat(), "fellow_id": person_id}
                     for row in changed for person_id in per_session[row.id]]})
    return changed


# ── New people ────────────────────────────────────────
def adopt_names(db: Session, added: list[Fellow]) -> None:
    """New people take over the sessions that only had their name."""
    by_name = {}
    for entry in db.query(ConferencePresenter).filter(ConferencePresenter.fellow_id.is_(None)):
        by_name.setdefault(name_key(entry.name), []).append(entry)
    for person in added:
        for entry in by_name.pop(name_key(person.name), []):
            taken = db.query(ConferencePresenter.id).filter(and_(
                ConferencePresenter.session_id == entry.session_id,
                ConferencePresenter.fellow_id == person.id)).first()
            if not taken:
                entry.fellow_id, entry.name = person.id, None
                db.flush()
