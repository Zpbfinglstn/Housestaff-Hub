"""Push back: a session falls out and what was planned moves one session later.

The talks move, not their contents: each session keeps its id, presenters,
topic and material and takes the date, time and place of the next one. The
first later session with neither a presenter nor a topic takes up the shift, so
nothing after it moves. Without one, the last talk needs a new date: the next
one of the rule, or one the chief gives.

Every push stores what it did and can be undone while nothing it touched has
changed since.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import NamedTuple

from sqlalchemy.orm import Session

from crud import conferences as crud
from crud.conferences import CANCELLED, SCHEDULED, Refused
from models import ConferenceLink, ConferencePush, ConferenceSeries, ConferenceSession
from services.audit import record_change
from services.conference_dates import next_slot


class Place(NamedTuple):
    """What belongs to the date, not to the talk."""

    date: date
    slot_date: date | None
    start_time: time | None
    location: str | None

    def to_json(self) -> list:
        return [v.isoformat() if hasattr(v, "isoformat") else v for v in self]

    @classmethod
    def from_json(cls, data: list) -> "Place":
        day, slot, start, location = data
        return cls(date.fromisoformat(day), slot and date.fromisoformat(slot),
                   start and time.fromisoformat(start), location)


def place_of(row: ConferenceSession) -> Place:
    return Place(row.date, row.slot_date, row.start_time, row.location)


def _put(row: ConferenceSession, place: Place) -> None:
    row.date, row.slot_date, row.start_time, row.location = place


@dataclass
class Plan:
    session: ConferenceSession
    new_date: date | None  # None: cancel
    moves: list = field(default_factory=list)  # (session, new place or None)
    absorbed: ConferenceSession | None = None  # the open session that takes up the shift
    pushes: bool = False  # others are affected too
    needs_date: bool = False  # the last talk has nowhere to go

    @property
    def plan_id(self) -> str:
        """Changes whenever the outcome would."""
        parts = [self.session.id, self.new_date, self.needs_date,
                 self.absorbed and [self.absorbed.id, self.absorbed.note, len(self.absorbed.links)],
                 [[row.id, crud.presenter_names(row), row.title, place_of(row).to_json(),
                   place and place.to_json()] for row, place in self.moves]]
        return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()[:16]


def _place_at_the_end(db: Session, series: ConferenceSeries, last: date,
                      extra_date: date | None) -> Place | None:
    if extra_date is not None:
        if extra_date <= last:
            raise Refused(422, f"The added date must be after {last}")
        return Place(extra_date, None, series.start_time, series.location)
    rows = crud.list_sessions(db, series_id=series.id, cancelled=True)
    skipped = crud.skipped_of(series)
    day = max([last, *(row.slot_date for row in rows if row.slot_date)])
    day = next_slot(crud.rule_of(series), day)
    while day in skipped:
        day = next_slot(crud.rule_of(series), day)
    return Place(day, day, series.start_time, series.location) if day else None


def plan(db: Session, row: ConferenceSession, new_date: date | None,
         extra_date: date | None = None) -> Plan:
    """What pushing back would do. ``new_date`` None cancels the session."""
    series = row.series
    if series is None:
        raise Refused(422, "This entry does not belong to a conference")
    if row.status != SCHEDULED:
        raise Refused(409, "This session is already cancelled")
    if new_date is not None and new_date <= row.date:
        raise Refused(422, "Pushing back needs a later date")
    result = Plan(row, new_date)
    later = [other for other in crud.list_sessions(db, row.date, series_id=series.id)
             if other.id != row.id and other.date > row.date]
    if new_date is not None:
        later = [other for other in later if other.date >= new_date]
        if crud.is_open(row) or not later or later[0].date != new_date:
            # Nobody is in the way there.
            result.moves = [(row, place_of(row)._replace(date=new_date))]
            return result
    elif crud.is_open(row):
        return result  # nothing planned that day, so nothing to push

    result.pushes = True
    movers, targets = [row], []
    for other in later:
        targets.append(place_of(other))
        if crud.is_open(other):
            result.absorbed = other
            break
        movers.append(other)
    if result.absorbed is None:
        end = _place_at_the_end(db, series, movers[-1].date, extra_date)
        result.needs_date = end is None
        targets.append(end)
    result.moves = list(zip(movers, targets))
    return result


def apply(db: Session, todo: Plan) -> tuple[ConferencePush | None, ConferenceSession | None]:
    """Carry out a plan. Returns the undo record and the cancelled session."""
    if todo.needs_date:
        raise Refused(422, "The last talk has no later date to move to. Add one (extra_date)")
    row, series = todo.session, todo.session.series
    if not todo.pushes:
        changes = {"status": CANCELLED} if todo.new_date is None else {"date": todo.new_date}
        crud.update_session(db, row, changes)
        return None, row if todo.new_date is None else None

    freed = place_of(row)
    before = [(mover, place_of(mover)) for mover, _ in todo.moves]
    snapshot = {"moves": [], "marker": None, "skipped": None, "absorbed": None, "carried": None}
    for mover, _ in todo.moves:
        mover.slot_date = None
    db.flush()  # free the dates first: they are unique
    if todo.absorbed is not None:
        _absorb(todo.absorbed, todo.moves[-1][0], snapshot)
        db.delete(todo.absorbed)
        db.flush()
    now = datetime.utcnow()
    for (mover, place), (_, old) in zip(todo.moves, before):
        _put(mover, place)
        mover.updated_at = now
        snapshot["moves"].append({"id": mover.id, "before": old.to_json(), "after": place.to_json()})
    marker = None
    if todo.new_date is None:
        marker = ConferenceSession(series=series, status=CANCELLED)
        _put(marker, freed)
        db.add(marker)
    elif freed.slot_date:
        crud.set_skipped(series, crud.skipped_of(series) | {freed.slot_date})
        snapshot["skipped"] = freed.slot_date.isoformat()
    db.flush()
    if todo.absorbed is not None:
        snapshot["carried"]["link_ids"] = [
            link.id for link in todo.moves[-1][0].links[snapshot["carried"].pop("links_before"):]]
    snapshot["marker"] = marker.id if marker else None
    # Letters as typed, so that docs/SECURITY.md's search finds them to erase.
    push = ConferencePush(series_id=series.id, from_date=freed.date, new_date=todo.new_date,
                          moved_count=len(todo.moves),
                          snapshot_json=json.dumps(snapshot, ensure_ascii=False))
    db.add(push)
    db.commit()
    record_change(db, "conference_push", "create", entity_id=push.id,
                  after=_facts(push, series, [(mover, old.date, place.date) for (mover, place), (_, old)
                                              in zip(todo.moves, before)]))
    return push, marker


def _absorb(empty: ConferenceSession, incoming: ConferenceSession, snapshot: dict) -> None:
    """A note or link on the open session stays with its date."""
    snapshot["absorbed"] = {
        "id": empty.id, "place": place_of(empty).to_json(), "note": empty.note,
        "links": [[link.title, link.url] for link in empty.links]}
    carried = {"id": incoming.id, "note_before": incoming.note,
               "links_before": len(incoming.links)}
    if empty.note:
        incoming.note = f"{incoming.note}\n{empty.note}" if incoming.note else empty.note
    for link in empty.links:
        incoming.links.append(ConferenceLink(title=link.title, url=link.url,
                                             position=len(incoming.links)))
    snapshot["carried"] = {**carried, "note_after": incoming.note}


def _facts(push: ConferencePush, series: ConferenceSeries, moves) -> dict:
    return {
        "id": push.id, "series_id": series.id, "conference": series.name,
        "from_date": push.from_date.isoformat(),
        "new_date": push.new_date.isoformat() if push.new_date else None,
        "undone": push.undone_at is not None,
        "moved": [{"from": old.isoformat(), "to": new.isoformat(), "title": row.title,
                   "presenters": crud.presenter_facts(row)} for row, old, new in moves]}


def list_pushes(db: Session, series_id: str) -> list[ConferencePush]:
    return (db.query(ConferencePush).filter(ConferencePush.series_id == series_id)
            .order_by(ConferencePush.created_at.desc()).all())


def undo(db: Session, push_id: str) -> ConferencePush:
    """Put everything back. Refused when something it touched has changed since."""
    push = db.get(ConferencePush, push_id)
    if push is None:
        raise Refused(404, "Push back not found")
    if push.undone_at is not None:
        raise Refused(409, "This was already undone")
    series = crud.get_series(db, push.series_id)
    data = json.loads(push.snapshot_json)
    rows = []
    for move in data["moves"]:
        row = db.get(ConferenceSession, move["id"])
        if (row is None or row.status != SCHEDULED or row.series_id != push.series_id
                or place_of(row).to_json() != move["after"]):
            raise Refused(409, "Some of these sessions were changed since. Undo later changes first")
        rows.append((row, Place.from_json(move["before"])))
    marker = db.get(ConferenceSession, data["marker"]) if data["marker"] else None
    if data["marker"] and (marker is None or marker.status != CANCELLED or crud.has_content(marker)):
        raise Refused(409, "The cancelled session was changed since, so this cannot be undone")

    moved = [(row, row.date, place.date) for row, place in rows]
    for row, _ in rows:
        row.slot_date = None
    if marker is not None:
        db.delete(marker)
    if data["skipped"]:
        crud.set_skipped(series, crud.skipped_of(series) - {date.fromisoformat(data["skipped"])})
    db.flush()
    now = datetime.utcnow()
    for row, place in rows:
        _put(row, place)
        row.updated_at = now
    if data["absorbed"]:
        _give_back(db, series, data)
    push.undone_at = now
    db.commit()
    record_change(db, "conference_push", "update", entity_id=push.id,
                  after=_facts(push, series, moved))
    return push


def _give_back(db: Session, series: ConferenceSeries, data: dict) -> None:
    empty, carried = data["absorbed"], data["carried"]
    row = ConferenceSession(id=empty["id"], series=series, status=SCHEDULED, note=empty["note"])
    _put(row, Place.from_json(empty["place"]))
    crud.set_links(row, [{"title": title, "url": url} for title, url in empty["links"]])
    db.add(row)
    incoming = db.get(ConferenceSession, carried["id"])
    if incoming.note == carried["note_after"]:
        incoming.note = carried["note_before"]
    incoming.links = [link for link in incoming.links if link.id not in carried["link_ids"]]
