"""Time-off and swap-request persistence (spec: phase 5).

Thin row operations plus the decision helpers the routers need; every write
audits via ``services.audit.record_change`` after it commits. Swapping a shift
is one transaction: the request and the shift row change together.
"""

from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session, aliased

from models import CallShift, Fellow, ShiftType, SwapRequest, TimeOff
from services.audit import _serialize, record_change

TIME_OFF_KINDS = ("vacation", "sick", "conference", "interview", "other")
REQUEST_STATUSES = ("pending", "approved", "denied", "cancelled")


# ── Time off ──────────────────────────────────────────
def create_time_off(db: Session, *, fellow_id, start_date, end_date, kind, note=None) -> TimeOff:
    row = TimeOff(fellow_id=fellow_id, start_date=start_date, end_date=end_date,
                  kind=kind, note=note)
    db.add(row)
    db.commit()
    db.refresh(row)
    record_change(db, "time_off", "create", after=row)
    return row


def get_time_off(db: Session, request_id: str) -> TimeOff | None:
    return db.query(TimeOff).filter(TimeOff.id == request_id).first()


def list_time_off(db: Session, fellow_id: str | None = None,
                  status: str | None = None) -> list[tuple]:
    """``(TimeOff, Fellow)`` tuples ordered by start date, then creation."""
    query = db.query(TimeOff, Fellow).join(Fellow, TimeOff.fellow_id == Fellow.id)
    if fellow_id:
        query = query.filter(TimeOff.fellow_id == fellow_id)
    if status:
        query = query.filter(TimeOff.status == status)
    return query.order_by(TimeOff.start_date, TimeOff.created_at).all()


def decide_time_off(db: Session, row: TimeOff, *, status: str, decided_at: datetime) -> TimeOff:
    """Apply a decision to a pending request; caller checks status first."""
    before = _serialize(row)
    row.status = status
    row.decided_at = decided_at
    db.commit()
    db.refresh(row)
    record_change(db, "time_off", "update", entity_id=row.id, before=before, after=row)
    return row


def cancel_time_off(db: Session, row: TimeOff, *, decided_at: datetime) -> TimeOff:
    """Cancel a pending row, or withdraw an approved one.

    Withdrawal is chief-only; the router enforces the role (the cancel route
    is on the fellow write allowlist). Once cancelled, the dates stop
    counting as unavailable for tally, autofill and apply.
    """
    return decide_time_off(db, row, status="cancelled", decided_at=decided_at)


def approved_unavailable(db: Session, start, end) -> set[tuple[str, date]]:
    """``(fellow_id, date)`` pairs of approved time off overlapping the range.

    The date objects match what ``services/call_logic`` expects; the router
    turns this into the ``frozenset`` handed to tally/autofill/apply.
    """
    rows = (
        db.query(TimeOff)
        .filter(TimeOff.status == "approved",
                TimeOff.start_date <= end,
                TimeOff.end_date >= start)
        .all()
    )
    pairs = set()
    for row in rows:
        first = max(row.start_date, start)
        last = min(row.end_date, end)
        day = first
        while day <= last:
            pairs.add((str(row.fellow_id), day))
            day += timedelta(days=1)
    return pairs


# ── Swap requests ─────────────────────────────────────
def cancel_pending_swaps(db: Session, shift_id: str, *,
                         decided_at: datetime | None = None,
                         exclude_id: str | None = None) -> list[SwapRequest]:
    """Cancel every pending swap on a shift that moved on or was deleted.

    The single helper every reassigning or deleting path calls (spec B.6):
    manual edit, delete, record cover, apply payback, undo cover or payback,
    and approving another swap on the same shift. Each cancellation is
    committed and audited like any decision, so it survives whatever the
    caller does next — including the cascade that deletes the requests with
    a deleted shift. ``exclude_id`` spares the request being decided.
    """
    rows = [
        row for row in db.query(SwapRequest)
        .filter(SwapRequest.shift_id == shift_id, SwapRequest.status == "pending")
        .all()
        if exclude_id is None or row.id != exclude_id
    ]
    if not rows:
        return []
    cancelled_at = decided_at or datetime.utcnow()
    before = {row.id: _serialize(row) for row in rows}
    for row in rows:
        row.status = "cancelled"
        row.decided_at = cancelled_at
    db.commit()
    for row in rows:
        db.refresh(row)
        record_change(db, "swap_request", "update", entity_id=row.id,
                      before=before[row.id], after=row)
    return rows


def create_swap_request(db: Session, *, shift_id, from_fellow_id,
                        to_fellow_id=None, note=None) -> SwapRequest:
    row = SwapRequest(shift_id=shift_id, from_fellow_id=from_fellow_id,
                      to_fellow_id=to_fellow_id, note=note)
    db.add(row)
    db.commit()
    db.refresh(row)
    record_change(db, "swap_request", "create", after=row)
    return row


def get_swap_request(db: Session, request_id: str) -> SwapRequest | None:
    return db.query(SwapRequest).filter(SwapRequest.id == request_id).first()


def get_swap_with_context(db: Session, request_id: str) -> tuple:
    """The joined ``(SwapRequest, CallShift, ShiftType, from, to)`` row.

    ``to`` is NULL for a give-away that no one has claimed yet, so the target
    join is outer; the inner joins hold because the cascade foreign keys
    guarantee the shift, type and giver exist whenever the request does.
    """
    from_fellow, to_fellow = aliased(Fellow), aliased(Fellow)
    return (
        db.query(SwapRequest, CallShift, ShiftType, from_fellow, to_fellow)
        .join(CallShift, SwapRequest.shift_id == CallShift.id)
        .join(ShiftType, CallShift.shift_type_id == ShiftType.id)
        .join(from_fellow, SwapRequest.from_fellow_id == from_fellow.id)
        .outerjoin(to_fellow, SwapRequest.to_fellow_id == to_fellow.id)
        .filter(SwapRequest.id == request_id)
        .one()
    )


def list_swap_requests(db: Session, status: str | None = None,
                       shift_id: str | None = None) -> list[tuple]:
    """``(SwapRequest, CallShift, ShiftType, from_fellow, to_fellow)`` tuples.

    Inner joins except the target, which is NULL for an unclaimed give-away.
    """
    from_fellow, to_fellow = aliased(Fellow), aliased(Fellow)
    query = (
        db.query(SwapRequest, CallShift, ShiftType, from_fellow, to_fellow)
        .join(CallShift, SwapRequest.shift_id == CallShift.id)
        .join(ShiftType, CallShift.shift_type_id == ShiftType.id)
        .join(from_fellow, SwapRequest.from_fellow_id == from_fellow.id)
        .outerjoin(to_fellow, SwapRequest.to_fellow_id == to_fellow.id)
    )
    if status:
        query = query.filter(SwapRequest.status == status)
    if shift_id:
        query = query.filter(SwapRequest.shift_id == shift_id)
    return query.order_by(SwapRequest.created_at).all()


def pending_swap_for_shift(db: Session, shift_id: str) -> SwapRequest | None:
    return (
        db.query(SwapRequest)
        .filter(SwapRequest.shift_id == shift_id, SwapRequest.status == "pending")
        .first()
    )


def decide_swap_request(db: Session, row: SwapRequest, *, status: str,
                        decided_at: datetime, shift: CallShift | None = None,
                        new_fellow_id: str | None = None,
                        create_payback: bool = False) -> SwapRequest:
    """Record the decision; on approval reassign the shift in one commit.

    ``shift``/``new_fellow_id`` are only passed for an approval: the shift row
    and the request change atomically so a crash cannot leave the request
    approved with the shift still on the old fellow. Spec B.6: any *other*
    pending swap on that shift is cancelled in the same transaction (the one
    helper, with this request excluded). ``create_payback`` is for a give-away
    only: the giver ends up owing the receiver the same shift type, built with
    the ledger's own ``open_payback``.
    """
    from crud import paybacks as crud_paybacks

    before = _serialize(row)
    shift_before = _serialize(shift) if shift is not None else None
    payback = None
    if shift is not None and new_fellow_id is not None:
        cancel_pending_swaps(
            db, shift.id, decided_at=decided_at, exclude_id=row.id)
        if create_payback:
            payback = crud_paybacks.open_payback(
                db, shift, debtor_id=row.from_fellow_id,
                creditor_id=new_fellow_id)
        row.to_fellow_id = new_fellow_id
        row.status = status
        row.decided_at = decided_at
        shift.fellow_id = new_fellow_id
        db.commit()
        db.refresh(row)
        record_change(db, "swap_request", "update", entity_id=row.id,
                      before=before, after=row)
        db.refresh(shift)
        record_change(db, "call_shift", "update", entity_id=shift.id,
                      before=shift_before, after=shift)
        if payback is not None:
            db.refresh(payback)
            record_change(db, "payback", "create", after=payback)
        return row
    row.status = status
    row.decided_at = decided_at
    db.commit()
    db.refresh(row)
    record_change(db, "swap_request", "update", entity_id=row.id, before=before, after=row)
    return row