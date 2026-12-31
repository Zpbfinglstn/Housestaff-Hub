"""Call/weekend scheduling persistence (spec: phase 4).

Thin row operations plus the seeded shift types; the arithmetic lives in
``services/call_logic.py`` (pure, no DB). Every write audits via
``services.audit.record_change`` after it commits, like the other crud
modules. Auto-fill runs (spec: phase B.8) live here too: a run records the
range, the count and a snapshot of what it wrote, so the chief can undo one.
"""

import json
from datetime import date, datetime

from sqlalchemy.orm import Session

from crud import call_pools as crud_pools
from crud import requests as crud_requests
from models import AutofillRun, CallShift, Fellow, Holiday, Payback, ShiftType, SwapRequest
from services import call_logic
from services.audit import _serialize, record_change, record_changes
from services.drafts import payback_status

# Seeded shift types: key, name, weight, color, days.
SEED_SHIFT_TYPES = [
    ("weeknight", "Weeknight", 1.0, "#3B82F6", call_logic.WEEKDAY),
    ("weekend_call", "Weekend call", 2.0, "#F59E0B", call_logic.WEEKEND),
    ("weekend_rounds", "Weekend rounds", 1.5, "#8B5CF6", call_logic.WEEKEND),
    ("holiday", "Holiday", 3.0, "#EF4444", call_logic.HOLIDAY),
]

# Columns the router may apply on update; ``note``/``color`` may be cleared
# to NULL, everything else is non-nullable (router rejects explicit nulls).
_UPDATABLE_SHIFT_TYPE_FIELDS = frozenset(
    {"key", "name", "weight", "color", "days", "active", "people_needed"})
_UPDATABLE_SHIFT_FIELDS = frozenset({"date", "shift_type_id", "fellow_id", "note"})


def seed_shift_types(db: Session) -> None:
    """Seed an empty table only.

    Re-adding a "missing" key on a later start would resurrect a type the
    chief renamed, or collide with its unique name and stop the app starting.
    """
    if db.query(ShiftType).first():
        return
    for key, name, weight, color, days in SEED_SHIFT_TYPES:
        db.add(ShiftType(key=key, name=name, weight=weight, color=color, days=days))
    db.commit()


# ── Shift types ───────────────────────────────────────
def list_shift_types(db: Session) -> list[ShiftType]:
    return db.query(ShiftType).order_by(ShiftType.key).all()


def get_shift_type(db: Session, shift_type_id: str) -> ShiftType | None:
    return db.query(ShiftType).filter(ShiftType.id == shift_type_id).first()


def get_shift_type_by_key(db: Session, key: str) -> ShiftType | None:
    return db.query(ShiftType).filter(ShiftType.key == key).first()


def _shift_type_key_taken(db: Session, key: str, exclude_id: str | None) -> bool:
    query = db.query(ShiftType).filter(ShiftType.key == key)
    if exclude_id:
        query = query.filter(ShiftType.id != exclude_id)
    return query.first() is not None


def _shift_type_name_taken(db: Session, name: str, exclude_id: str | None) -> bool:
    query = db.query(ShiftType).filter(ShiftType.name == name)
    if exclude_id:
        query = query.filter(ShiftType.id != exclude_id)
    return query.first() is not None


def _shift_type_facts(db: Session, row: ShiftType) -> dict:
    """For the change log: the row, and who may take it once that is limited."""
    facts, rules = _serialize(row), crud_pools.rules_by_type(db).get(row.id)
    return {**facts, "rules": crud_pools.rule_facts(rules)} if rules else facts


def create_shift_type(db: Session, *, key, name, weight, color, days, active=True,
                      people_needed=1, rule: dict | None = None) -> ShiftType:
    """``rule``: the arguments of ``crud/call_pools.set_rule``, None for everybody."""
    if _shift_type_key_taken(db, key, None):
        raise ValueError(f"Shift type key '{key}' already exists")
    if _shift_type_name_taken(db, name, None):
        raise ValueError(f"Shift type name '{name}' already exists")
    row = ShiftType(key=key, name=name, weight=weight, color=color, days=days, active=active,
                    people_needed=people_needed)
    db.add(row)
    if rule:
        db.flush()
        crud_pools.set_rule(db, row, **rule)
    db.commit()
    db.refresh(row)
    record_change(db, "shift_type", "create", after=_shift_type_facts(db, row))
    return row


def update_shift_type(db: Session, row: ShiftType, rule: dict | None = None,
                      **changes) -> ShiftType:
    """Apply the fields the caller explicitly set (router rejects nulls first)."""
    # Uniqueness is checked against the *candidate* values before mutating,
    # so a rejected update leaves the row untouched.
    new_key = changes.get("key", row.key)
    new_name = changes.get("name", row.name)
    if new_key and _shift_type_key_taken(db, new_key, row.id):
        raise ValueError(f"Shift type key '{new_key}' already exists")
    if new_name and _shift_type_name_taken(db, new_name, row.id):
        raise ValueError(f"Shift type name '{new_name}' already exists")
    before = _shift_type_facts(db, row)
    for field, value in changes.items():
        if field in _UPDATABLE_SHIFT_TYPE_FIELDS:
            setattr(row, field, value)
    if rule:
        crud_pools.set_rule(db, row, **rule)
    db.commit()
    db.refresh(row)
    record_change(db, "shift_type", "update", entity_id=row.id, before=before,
                  after=_shift_type_facts(db, row))
    return row


# ── Shifts ────────────────────────────────────────────
def _shift_query(db: Session, start: date | None, end: date | None):
    query = db.query(CallShift)
    if start:
        query = query.filter(CallShift.date >= start)
    if end:
        query = query.filter(CallShift.date <= end)
    return query


def list_shift_rows(db: Session, start: date | None = None, end: date | None = None):
    """``(CallShift, ShiftType, Fellow)`` tuples for the range, ordered."""
    query = (
        db.query(CallShift, ShiftType, Fellow)
        .join(ShiftType, CallShift.shift_type_id == ShiftType.id)
        .join(Fellow, CallShift.fellow_id == Fellow.id)
    )
    if start:
        query = query.filter(CallShift.date >= start)
    if end:
        query = query.filter(CallShift.date <= end)
    return query.order_by(CallShift.date, ShiftType.key, Fellow.name).all()


def shift_facts(db: Session, start: date | None = None, end: date | None = None):
    """``(date, type_key, worker_id, credited_id | None)`` — the tally/autofill input.

    The credit is the stored one, except for covers that nobody can repay any
    more because somebody left (``_unpaid_credit``).
    """
    query = (
        db.query(CallShift.date, ShiftType.key, CallShift.fellow_id, CallShift.credit_fellow_id,
                 CallShift.id)
        .join(ShiftType, CallShift.shift_type_id == ShiftType.id)
    )
    if start:
        query = query.filter(CallShift.date >= start)
    if end:
        query = query.filter(CallShift.date <= end)
    rows = query.order_by(CallShift.date).all()
    moved = _unpaid_credit(db) if any(credit for *_, credit, _ in rows) else {}
    return [(day, key, worker, moved.get(shift_id, credit))
            for day, key, worker, credit, shift_id in rows]


def _unpaid_credit(db: Session) -> dict[str, str]:
    """``{shift id: fellow id}`` for covers whose debt died with a departure.

    A covered shift counts for the debtor because the coverer gets one back.
    If the debtor or the creditor is no longer an active fellow, that will not
    happen: the shift then counts for the coverer, who did the work. Otherwise
    a coverer would have worked for nothing, or a debtor would keep the points
    of a shift they never repay. What was repaid stays as it is, and so does a
    debt that the chief forgave a fellow who is still here.
    """
    active = {str(f.id) for f in active_fellows(db)}
    credit = {}
    # In the order it happened: a shift that was covered twice moves twice.
    for row in (db.query(Payback)
                .filter(Payback.cover_shift_id.is_not(None), payback_status() != "repaid")
                .order_by(Payback.created_at, Payback.id)):
        shift_id, debtor, creditor = row.cover_shift_id, row.debtor_fellow_id, row.creditor_fellow_id
        lost = debtor not in active or (row.status == "owed" and creditor not in active)
        if shift_id not in credit:
            shift = get_shift(db, shift_id)
            if shift is None:
                continue
            credit[shift_id] = shift.credit_fellow_id or shift.fellow_id
        if lost and credit[shift_id] == debtor:
            credit[shift_id] = creditor
    return credit


def get_shift(db: Session, shift_id: str) -> CallShift | None:
    return db.query(CallShift).filter(CallShift.id == shift_id).first()


def shift_exists(db: Session, shift_date: date, shift_type_id: str, fellow_id: str,
                 exclude_id: str | None = None) -> bool:
    query = db.query(CallShift).filter(
        CallShift.date == shift_date,
        CallShift.shift_type_id == shift_type_id,
        CallShift.fellow_id == fellow_id,
    )
    if exclude_id:
        query = query.filter(CallShift.id != exclude_id)
    return query.first() is not None


def create_shift(db: Session, *, shift_date, shift_type_id, fellow_id, note=None) -> CallShift:
    row = CallShift(date=shift_date, shift_type_id=shift_type_id,
                    fellow_id=fellow_id, note=note)
    db.add(row)
    db.commit()
    db.refresh(row)
    record_change(db, "call_shift", "create", after=row)
    return row


def bulk_create_shifts(db: Session, rows: list[dict], *, source: str,
                       autofill_run_id: str | None = None) -> list[CallShift]:
    """Insert a validated batch in one commit; one audit entry for the batch."""
    created = [
        CallShift(date=r["date"], shift_type_id=r["shift_type_id"],
                  fellow_id=r["fellow_id"], note=r.get("note"), reason=r.get("reason"),
                  reason_from=r.get("reason_from"), reason_to=r.get("reason_to"),
                  autofill_run_id=autofill_run_id)
        for r in rows
    ]
    db.add_all(created)
    db.commit()
    for row in created:
        db.refresh(row)
    record_change(
        db, "call_shift", "create",
        after={"count": len(created), "source": source,
               "shifts": [_serialize(r) for r in created]},
    )
    return created


def update_shift(db: Session, row: CallShift, **changes) -> CallShift:
    """Apply the fields the caller explicitly set (router validates first)."""
    before = _serialize(row)
    old = (row.date, str(row.shift_type_id), str(row.fellow_id))
    for field, value in changes.items():
        if field in _UPDATABLE_SHIFT_FIELDS:
            setattr(row, field, value)
    if (row.date, str(row.shift_type_id), str(row.fellow_id)) != old:
        # Spec B.6: a pending swap was agreed for this fellow, date and type.
        # Cancel and audit it here, with the one helper every path uses.
        crud_requests.cancel_pending_swaps(db, row.id)
    db.commit()
    db.refresh(row)
    record_change(db, "call_shift", "update", entity_id=row.id, before=before, after=row)
    return row


def delete_shift(db: Session, row: CallShift) -> None:
    from crud import paybacks as crud_paybacks

    before = _serialize(row)
    # Spec B.6: cancel and audit the pending swaps first — the cascade would
    # delete their rows (and any audit of them) with the shift.
    crud_requests.cancel_pending_swaps(db, row.id)
    crud_paybacks.reopen_repaid_with(db, row)
    db.delete(row)
    db.commit()
    record_change(db, "call_shift", "delete", entity_id=row.id, before=before)


# ── Holidays ──────────────────────────────────────────
def list_holidays(db: Session) -> list[Holiday]:
    return db.query(Holiday).order_by(Holiday.date).all()


def holiday_names(db: Session) -> dict[date, str]:
    return {row.date: row.name for row in db.query(Holiday).order_by(Holiday.date)}


def holiday_dates(db: Session) -> set[date]:
    return set(holiday_names(db))


def add_us_holidays(db: Session, year: int) -> tuple[int, int, list[Holiday]]:
    """Insert the US federal holidays of ``year``; existing dates are kept.

    Returns ``(added, skipped, added_rows)``. One audit entry lists what was
    added; a no-op call records nothing.
    """
    existing = {row.date for row in db.query(Holiday)}
    added = []
    skipped = 0
    for holiday_date, name in call_logic.us_federal_holidays(year):
        if holiday_date in existing:
            skipped += 1
            continue
        row = Holiday(date=holiday_date, name=name)
        db.add(row)
        added.append(row)
    db.commit()
    for row in added:
        db.refresh(row)
    if added:
        record_change(
            db, "holiday", "create",
            after={"year": year, "count": len(added),
                   "holidays": [_serialize(r) for r in added]},
        )
    return len(added), skipped, added


# ── People / lookups the router needs ─────────────────
def active_fellows(db: Session) -> list[Fellow]:
    """People who take call: ``role='fellow'`` and ``active``, by name."""
    return (
        db.query(Fellow)
        .filter(Fellow.role == "fellow", Fellow.active.is_(True))
        .order_by(Fellow.name)
        .all()
    )


def weights_map(db: Session) -> dict[str, float]:
    return {row.key: row.weight for row in db.query(ShiftType).all()}


# ── Auto-fill runs (spec: phase B.8) ──────────────────
def create_run(db: Session, rows: list[dict], *, start: date, end: date) -> AutofillRun:
    """Record a run before its shifts are written.

    Adds and flushes the run so ``bulk_create_shifts`` can tag the shifts with
    its id and commit run and shifts together; ``snapshot_run`` then stores
    what was written.
    """
    run = AutofillRun(start_date=start, end_date=end, shift_count=len(rows))
    db.add(run)
    db.flush()
    return run


def snapshot_run(db: Session, run: AutofillRun, created: list[CallShift]) -> None:
    """Store the run's shifts as written, so undo can tell unchanged from changed."""
    run.shifts_json = json.dumps(
        [
            {
                "shift_id": str(shift.id),
                "fellow_id": str(shift.fellow_id),
                "date": shift.date.isoformat(),
                "shift_type_id": str(shift.shift_type_id),
            }
            for shift in created
        ]
    )
    db.commit()
    record_change(db, "autofill_run", "create", entity_id=run.id, after=_serialize(run))


def list_runs(db: Session) -> list[AutofillRun]:
    return (
        db.query(AutofillRun)
        .order_by(AutofillRun.created_at.desc(), AutofillRun.id)
        .all()
    )


def get_run(db: Session, run_id: str) -> AutofillRun | None:
    return db.query(AutofillRun).filter(AutofillRun.id == run_id).first()


def undo_run(db: Session, run: AutofillRun) -> tuple[int, list[dict]]:
    """Delete the shifts the run wrote that are untouched since; report the rest.

    A shift is untouched when it still exists with the fellow, date and type
    the run recorded. Everything else is kept and reported with its reason:
    ``reassigned`` (which is also what an approved swap does), ``moved`` (the
    date or type changed), ``part of a cover or payback``, or ``already
    deleted``. Deleted shifts have their pending swaps cancelled and are
    audited like any manual delete, but all in one commit: a year of a large
    program is thousands of shifts.
    """
    from crud import paybacks as crud_paybacks

    before = _serialize(run)
    snapshot = json.loads(run.shifts_json or "[]")
    ids = [entry["shift_id"] for entry in snapshot]
    shifts = {}
    for at in range(0, len(ids), 500):
        shifts.update((shift.id, shift) for shift in
                      db.query(CallShift).filter(CallShift.id.in_(ids[at:at + 500])))
    tied = crud_paybacks.tied_ids(db)
    gone, kept = [], []
    for entry in snapshot:
        shift = shifts.get(entry["shift_id"])
        if shift is None:
            kept.append({"shift_id": entry["shift_id"], "date": entry["date"],
                         "fellow_id": entry["fellow_id"], "reason": "already deleted"})
            continue
        # Tied first: a covered shift also changed fellow, and the cover is the
        # reason the chief needs to see (undo the cover, not the reassignment).
        if shift.credit_fellow_id is not None or shift.id in tied:
            kept.append({"shift_id": str(shift.id), "date": shift.date.isoformat(),
                         "fellow_id": str(shift.fellow_id),
                         "reason": "part of a cover or payback"})
            continue
        if str(shift.fellow_id) != entry["fellow_id"]:
            kept.append({"shift_id": str(shift.id), "date": shift.date.isoformat(),
                         "fellow_id": str(shift.fellow_id), "reason": "reassigned"})
            continue
        if shift.date.isoformat() != entry["date"] or str(shift.shift_type_id) != entry["shift_type_id"]:
            kept.append({"shift_id": str(shift.id), "date": shift.date.isoformat(),
                         "fellow_id": str(shift.fellow_id), "reason": "moved"})
            continue
        gone.append((shift, _serialize(shift)))
    swapped = {shift_id for (shift_id,) in
               db.query(SwapRequest.shift_id).filter(SwapRequest.status == "pending")}
    for shift, _ in gone:
        if shift.id in swapped:
            crud_requests.cancel_pending_swaps(db, shift.id)
    for shift, _ in gone:
        db.delete(shift)
    run.undone_at = datetime.utcnow()
    db.commit()
    record_changes(db, "call_shift", "delete", [(facts["id"], facts, None) for _, facts in gone])
    record_change(db, "autofill_run", "update", entity_id=run.id,
                  before=before, after=_serialize(run))
    return len(gone), kept