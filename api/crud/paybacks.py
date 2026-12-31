"""Covered shifts and the paybacks they create.

``call_shifts.fellow_id`` is who works a shift, ``credit_fellow_id`` whom it
counts for. A cover changes the first and pins the second to the fellow who was
due, so points stay where they were and the debt lives only in the ledger. A
payback does the same on one of the creditor's shifts. In every function here
the shift and the ledger row change in one commit.
"""

from datetime import datetime

from sqlalchemy import or_
from sqlalchemy.orm import Session

from crud import requests as crud_requests
from models import CallShift, Payback, ShiftType
from services.audit import _serialize, record_change
from services.drafts import payback_status

OWED, REPAID, FORGIVEN = "owed", "repaid", "forgiven"


class ShiftMoved(ValueError):
    """The shift is not where the ledger row left it, so it cannot be undone."""


def open_payback(db: Session, shift: CallShift, *, debtor_id: str,
                 creditor_id: str, reason: str = "other",
                 note: str | None = None) -> Payback:
    """Record a debt for ``shift``; call it before the shift moves. Not committed.

    The one place a debt is built: record_cover uses it, and approving a
    give-away with ``create_payback`` does too (spec B.7). The shift keeps
    counting for whoever it counted for: the debt is the compensation, and
    points on top of it would repay the creditor twice.
    """
    type_row = db.query(ShiftType).filter(ShiftType.id == shift.shift_type_id).one()
    row = Payback(
        debtor_fellow_id=debtor_id, creditor_fellow_id=creditor_id,
        covered_date=shift.date, covered_type_id=type_row.id,
        covered_type_key=type_row.key, covered_type_name=type_row.name,
        cover_shift_id=shift.id, reason=reason, note=note)
    db.add(row)
    credit = shift.credit_fellow_id or debtor_id
    shift.credit_fellow_id = None if credit == creditor_id else credit
    return row


def list_paybacks(db: Session, status: str | None = None,
                  fellow_id: str | None = None) -> list[Payback]:
    query = db.query(Payback)
    if status:
        query = query.filter(payback_status() == status)
    if fellow_id:
        query = query.filter(or_(Payback.debtor_fellow_id == fellow_id,
                                 Payback.creditor_fellow_id == fellow_id))
    return query.order_by(Payback.covered_date, Payback.created_at, Payback.id).all()


def get_payback(db: Session, payback_id: str) -> Payback | None:
    return db.query(Payback).filter(Payback.id == payback_id).first()


def is_tied(db: Session, shift: CallShift) -> bool:
    """True for a shift that is part of a cover or payback.

    Moving it would leave its credit or its debt with the wrong people.
    """
    return shift.credit_fellow_id is not None or db.query(Payback).filter(
        or_(Payback.cover_shift_id == shift.id, Payback.repay_shift_id == shift.id)
    ).first() is not None


def tied_ids(db: Session) -> set[str]:
    """Every shift the ledger refers to; ``is_tied`` for many shifts at once."""
    return {shift_id for pair in db.query(Payback.cover_shift_id, Payback.repay_shift_id)
            for shift_id in pair if shift_id}


def _holder_elsewhere(db: Session, shift: CallShift, fellow_id: str) -> bool:
    return db.query(CallShift).filter(
        CallShift.date == shift.date, CallShift.shift_type_id == shift.shift_type_id,
        CallShift.fellow_id == fellow_id, CallShift.id != shift.id).first() is not None


def _covered_since(db: Session, shift: CallShift, row: Payback | None = None) -> bool:
    """Whether the shift was covered again (after ``row``).

    Its holder does not tell: a shift can come back to the same person.
    """
    query = db.query(Payback).filter(Payback.cover_shift_id == shift.id)
    if row is not None:
        query = query.filter(Payback.id != row.id, Payback.created_at >= row.created_at)
    return query.first() is not None


def record_cover(db: Session, shift: CallShift, coverer_id: str, *, payback_owed: bool,
                 reason: str, note: str | None) -> Payback | None:
    """Give ``shift`` to the coverer; the fellow who was due owes it back.

    Covering a shift that is itself a cover or payback keeps the credit where
    it is and adds a debt, so chains net out. Without a payback the shift
    simply counts for the coverer from now on.
    """
    shift_before, row = _serialize(shift), None
    # Spec B.6: the shift is about to move, so any pending swap on it is stale.
    crud_requests.cancel_pending_swaps(db, shift.id)
    if payback_owed:
        row = open_payback(db, shift, debtor_id=shift.fellow_id,
                           creditor_id=coverer_id, reason=reason, note=note)
    shift.fellow_id = coverer_id
    db.commit()
    db.refresh(shift)
    record_change(db, "call_shift", "update", entity_id=shift.id, before=shift_before, after=shift)
    if row is not None:
        db.refresh(row)
        record_change(db, "payback", "create", after=row)
    return row


def undo_cover(db: Session, row: Payback) -> CallShift:
    """Take a mistaken cover back: the shift returns and the debt is removed."""
    shift = db.query(CallShift).filter(CallShift.id == row.cover_shift_id).first()
    if shift is None or shift.fellow_id != row.creditor_fellow_id:
        raise ShiftMoved
    if _covered_since(db, shift, row) or _holder_elsewhere(db, shift, row.debtor_fellow_id):
        raise ShiftMoved
    before, shift_before = _serialize(row), _serialize(shift)
    crud_requests.cancel_pending_swaps(db, shift.id)
    credit = shift.credit_fellow_id or shift.fellow_id
    shift.fellow_id = row.debtor_fellow_id
    shift.credit_fellow_id = None if credit == row.debtor_fellow_id else credit
    db.delete(row)
    db.commit()
    db.refresh(shift)
    record_change(db, "call_shift", "update", entity_id=shift.id, before=shift_before, after=shift)
    record_change(db, "payback", "delete", entity_id=before["id"], before=before)
    return shift


def settle(db: Session, row: Payback, status: str, shift: CallShift | None = None) -> Payback:
    """Close a debt; with ``shift`` (the creditor's) the debtor works that one."""
    before = _serialize(row)
    shift_before = _serialize(shift)
    if shift is not None:
        # Spec B.6: the debtor takes the shift over, so a pending swap on it
        # is stale and must not be approved afterwards.
        crud_requests.cancel_pending_swaps(db, shift.id)
    row.status = status
    row.settled_at = datetime.utcnow()
    if shift is not None:
        row.repay_shift_id = shift.id
        shift.fellow_id = row.debtor_fellow_id
        shift.credit_fellow_id = row.creditor_fellow_id
    db.commit()
    _audit_with_shift(db, row, before, shift, shift_before)
    return row


def reopen(db: Session, row: Payback) -> Payback:
    """Undo ``settle``: the debt is owed again and a repaying shift goes back."""
    shift = db.query(CallShift).filter(CallShift.id == row.repay_shift_id).first()
    if shift is not None and (
            shift.fellow_id != row.debtor_fellow_id
            or shift.credit_fellow_id != row.creditor_fellow_id
            or _covered_since(db, shift)
            or _holder_elsewhere(db, shift, row.creditor_fellow_id)):
        raise ShiftMoved
    before, shift_before = _serialize(row), _serialize(shift)
    if shift is not None:
        # Spec B.6: the shift goes back to the creditor, so a pending swap on
        # it is stale.
        crud_requests.cancel_pending_swaps(db, shift.id)
    row.status, row.settled_at, row.repay_shift_id = OWED, None, None
    if shift is not None:
        shift.fellow_id = row.creditor_fellow_id
        shift.credit_fellow_id = None
    db.commit()
    _audit_with_shift(db, row, before, shift, shift_before)
    return row


def reopen_repaid_with(db: Session, shift: CallShift) -> None:
    """``shift`` is about to be deleted: what it repaid is owed again."""
    rows = db.query(Payback).filter(
        Payback.repay_shift_id == shift.id, Payback.status == REPAID).all()
    before = {row.id: _serialize(row) for row in rows}
    for row in rows:
        row.status, row.settled_at, row.repay_shift_id = OWED, None, None
    if rows:
        db.commit()
    for row in rows:
        _audit_with_shift(db, row, before[row.id], None, None)


def _audit_with_shift(db, row, before, shift, shift_before) -> None:
    db.refresh(row)
    record_change(db, "payback", "update", entity_id=row.id, before=before, after=row)
    if shift is not None:
        db.refresh(shift)
        record_change(db, "call_shift", "update", entity_id=shift.id,
                      before=shift_before, after=shift)
