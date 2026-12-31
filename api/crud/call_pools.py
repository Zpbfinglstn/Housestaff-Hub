"""Trainee groups and who may take which shift type (the rows only).

What the rows mean is in ``services/call_pools.py``. Group writes are audited
here; a rule is part of its shift type and is audited with it.
"""

import json
from datetime import date

from sqlalchemy.orm import Session

from models import CallShift, Fellow, ShiftType, ShiftTypeRule, TraineeGroup, TraineeGroupMember
from services import call_pools, people
from services.audit import record_change
from services.call_logic import name_key


# ── Rules ─────────────────────────────────────────────
def rules_by_type(db: Session) -> dict[str, list[ShiftTypeRule]]:
    """Every rule by shift type id, oldest first."""
    found = {}
    for row in db.query(ShiftTypeRule):
        found.setdefault(row.shift_type_id, []).append(row)
    for rows in found.values():
        rows.sort(key=lambda row: row.starts_on or date.min)
    return found


def rule_of(row: ShiftTypeRule) -> call_pools.Rule:
    return call_pools.Rule(row.starts_on, frozenset(json.loads(row.levels)),
                           frozenset(json.loads(row.group_ids)))


def rule_facts(rows: list[ShiftTypeRule]) -> list[dict]:
    """The rules of one type, for the change log."""
    return [{"starts_on": row.starts_on.isoformat() if row.starts_on else None,
             "levels": json.loads(row.levels), "group_ids": json.loads(row.group_ids)}
            for row in rows]


def default_start(db: Session, shift_type: ShiftType, today: date) -> date | None:
    """When a new rule starts if the chief does not say.

    From the beginning for a type nobody has worked yet, else from today: the
    shifts so far were shared by the people who could take them at the time.
    """
    worked = db.query(CallShift.id).filter(
        CallShift.shift_type_id == shift_type.id, CallShift.date < today).first()
    return today if worked else None


def set_rule(db: Session, shift_type: ShiftType, *, levels: list[int], group_ids: list[str],
             starts_on: date | None) -> None:
    """Who may take the type from ``starts_on`` on. Not committed.

    Replaces every rule that would start on that day or later; earlier ones
    stay in force until then.
    """
    rows = db.query(ShiftTypeRule).filter(ShiftTypeRule.shift_type_id == shift_type.id).all()
    kept = [row for row in rows
            if starts_on is not None and (row.starts_on is None or row.starts_on < starts_on)]
    for row in rows:
        if row not in kept:
            db.delete(row)
    if kept or levels or group_ids:
        db.add(ShiftTypeRule(shift_type_id=shift_type.id, starts_on=starts_on,
                             levels=json.dumps(sorted(set(levels))),
                             group_ids=json.dumps(sorted(set(group_ids)))))


# ── Groups ────────────────────────────────────────────
def list_groups(db: Session) -> list[TraineeGroup]:
    return db.query(TraineeGroup).order_by(TraineeGroup.name).all()


def get_group(db: Session, group_id: str) -> TraineeGroup | None:
    return db.query(TraineeGroup).filter(TraineeGroup.id == group_id).first()


def name_taken(db: Session, name: str, exclude_id: str | None = None) -> bool:
    return any(name_key(row.name) == name_key(name) and row.id != exclude_id
               for row in db.query(TraineeGroup))


def types_using(db: Session, group_id: str) -> list[ShiftType]:
    """Shift types with a rule, past or present, that names the group."""
    ids = {row.shift_type_id for row in db.query(ShiftTypeRule)
           if group_id in json.loads(row.group_ids)}
    return [row for row in db.query(ShiftType).order_by(ShiftType.key) if row.id in ids]


def _facts(group: TraineeGroup) -> dict:
    return {
        "id": group.id, "name": group.name, "color": group.color,
        "levels": json.loads(group.levels),
        "members": [{"fellow_id": m.fellow_id,
                     "start_date": m.start_date.isoformat() if m.start_date else None,
                     "end_date": m.end_date.isoformat() if m.end_date else None}
                    for m in group.members]}


def save_group(db: Session, group: TraineeGroup | None, changes: dict) -> TraineeGroup:
    """Create (``group`` None) or update. ``members`` replaces the whole list."""
    before = _facts(group) if group else None
    if group is None:
        group = TraineeGroup(levels="[]")
        db.add(group)
    for name in ("name", "color"):
        if name in changes:
            setattr(group, name, changes[name])
    if "levels" in changes:
        group.levels = json.dumps(sorted(set(changes["levels"])))
    if "members" in changes:
        group.members = [TraineeGroupMember(**member) for member in changes["members"]]
    db.commit()
    db.refresh(group)
    record_change(db, "trainee_group", "update" if before else "create", entity_id=group.id,
                  before=before, after=_facts(group))
    return group


def delete_group(db: Session, group: TraineeGroup) -> None:
    before = _facts(group)
    db.delete(group)
    db.commit()
    record_change(db, "trainee_group", "delete", entity_id=before["id"], before=before)


# ── Both, for the calculations ────────────────────────
def load_pools(db: Session) -> call_pools.Pools:
    keys = {row.id: row.key for row in db.query(ShiftType)}
    rules = {keys[type_id]: [rule_of(row) for row in rows]
             for type_id, rows in rules_by_type(db).items()}
    everybody = {str(person.id): person for person in db.query(Fellow)}
    groups = {
        str(group.id): call_pools.Group(
            frozenset(json.loads(group.levels)),
            tuple((m.fellow_id, m.start_date, m.end_date) for m in group.members))
        for group in list_groups(db)}
    return call_pools.Pools(
        rules, groups, sorted(everybody),
        lambda fellow_id, day: people.training_level(everybody[fellow_id], day),
        people.level_year)
