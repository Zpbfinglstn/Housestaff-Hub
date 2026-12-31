"""Call rules, rotation aliases and rather-not dates (the rows only).

What the rules mean is in ``services/call_rules.py``; every write is audited.
"""

import json
from datetime import date, timedelta

from sqlalchemy.orm import Session

from models import CallPreference, CallRules, Fellow, RotationAlias
from services.audit import _serialize, record_change
from services.call_logic import academic_year, name_key


# ── Rules ─────────────────────────────────────────────
def get_rules(db: Session) -> dict:
    """The saved rules, or the defaults: nothing exempt, nothing made up."""
    row = db.query(CallRules).first()
    return {
        "exempt_rotations": json.loads(row.exempt_rotations) if row else [],
        "no_call_sessions": json.loads(row.no_call_sessions) if row else [],
        "make_up_exempt_call": row.make_up_exempt_call if row else False,
        "preference_day_cap": row.preference_day_cap if row else 20,
    }


def list_aliases(db: Session) -> list[tuple[RotationAlias, Fellow]]:
    return (
        db.query(RotationAlias, Fellow)
        .join(Fellow, RotationAlias.fellow_id == Fellow.id)
        .order_by(RotationAlias.name_key)
        .all()
    )


def _snapshot(db: Session) -> dict:
    return {**get_rules(db), "rotation_aliases": [
        {"name": alias.name, "fellow_id": alias.fellow_id} for alias, _ in list_aliases(db)]}


def update_rules(db: Session, changes: dict) -> None:
    """Apply validated ``changes``; ``rotation_aliases`` replaces the whole list."""
    before = _snapshot(db)
    row = db.query(CallRules).first()
    if row is None:
        row = CallRules(id=1)
        db.add(row)
    for name in ("exempt_rotations", "no_call_sessions"):
        if name in changes:
            setattr(row, name, json.dumps(changes[name], ensure_ascii=False))
    for name in ("make_up_exempt_call", "preference_day_cap"):
        if name in changes:
            setattr(row, name, changes[name])
    if "rotation_aliases" in changes:
        db.query(RotationAlias).delete()
        for alias in changes["rotation_aliases"]:
            db.add(RotationAlias(name_key=name_key(alias["name"]), name=alias["name"],
                                 fellow_id=alias["fellow_id"]))
    db.commit()
    record_change(db, "call_rules", "update", before=before, after=_snapshot(db))


# ── Rather-not dates ──────────────────────────────────
def list_preferences(db: Session, fellow_id: str | None = None, start: date | None = None,
                     end: date | None = None) -> list[tuple[CallPreference, Fellow]]:
    query = db.query(CallPreference, Fellow).join(Fellow, CallPreference.fellow_id == Fellow.id)
    if fellow_id:
        query = query.filter(CallPreference.fellow_id == fellow_id)
    if start:
        query = query.filter(CallPreference.end_date >= start)
    if end:
        query = query.filter(CallPreference.start_date <= end)
    return query.order_by(CallPreference.start_date, Fellow.name, CallPreference.id).all()


def preference_pairs(db: Session, start: date, end: date) -> frozenset:
    """``(fellow_id, date)`` pairs of the rather-not dates in the range."""
    pairs = set()
    for row, _ in list_preferences(db, start=start, end=end):
        first, last = max(row.start_date, start), min(row.end_date, end)
        pairs.update((row.fellow_id, first + timedelta(days=k))
                     for k in range((last - first).days + 1))
    return frozenset(pairs)


def preference_days(db: Session, fellow_id: str, day: date) -> int:
    """Rather-not days this fellow has in the academic year of ``day``."""
    return sum(1 for fid, _ in preference_pairs(db, *academic_year(day)) if fid == fellow_id)


def get_preference(db: Session, preference_id: str) -> CallPreference | None:
    return db.query(CallPreference).filter(CallPreference.id == preference_id).first()


def add_preference(db: Session, *, fellow_id, start_date, end_date, note=None) -> CallPreference:
    """Write the row without committing. From here on no other request can write,
    so what the caller checks next still holds when it commits."""
    row = CallPreference(fellow_id=fellow_id, start_date=start_date, end_date=end_date, note=note)
    db.add(row)
    db.flush()
    return row


def keep_preference(db: Session, row: CallPreference) -> CallPreference:
    db.commit()
    db.refresh(row)
    record_change(db, "call_preference", "create", after=row)
    return row


def delete_preference(db: Session, row: CallPreference) -> None:
    before = _serialize(row)
    db.delete(row)
    db.commit()
    record_change(db, "call_preference", "delete", entity_id=before["id"], before=before)
