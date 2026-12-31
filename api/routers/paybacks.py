"""Covers and paybacks (prefix /api/call).

When a fellow calls out, the chief gives the shift to a coverer and the fellow
who was due owes one back. The chief later repays it by moving one of the
coverer's shifts to the debtor, or closes it without a shift. Everyone may read
the ledger and the balances; the reason and the note of a cover (it may say
"sick") are for the chief only. All writes are chief-only by the access policy.
"""

from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from crud import call as crud_call
from crud import call_pools as crud_pools
from crud import fellows as crud_fellows
from crud import paybacks as crud_paybacks
from crud import requests as crud_requests
from crud import settings as crud_settings
from database import get_db
from routers.call import active_fellow, refuse_ineligible
from schemas import (
    PAYBACK_STATUSES,
    CallShiftResponse,
    CoverRequest,
    PaybackApplyRequest,
    PaybackBalance,
    PaybackChangeResponse,
    PaybackListResponse,
    PaybackOption,
    PaybackOptionsResponse,
    PaybackResponse,
)
from services import call_context, clock
from services.access_policy import request_role
from services.auth_service import CHIEF

router = APIRouter()


def _type_key(row) -> str:
    """The type's current key; the copy only if the type is gone."""
    return row.covered_type.key if row.covered_type else row.covered_type_key


def _payback_response(row, chief: bool = True) -> PaybackResponse:
    return PaybackResponse(
        id=str(row.id),
        debtor_fellow_id=str(row.debtor.id),
        debtor_name=row.debtor.name,
        creditor_fellow_id=str(row.creditor.id),
        creditor_name=row.creditor.name,
        covered_date=row.covered_date,
        shift_type_id=row.covered_type_id,
        shift_type_key=_type_key(row),
        shift_type_name=row.covered_type.name if row.covered_type else row.covered_type_name,
        cover_shift_id=row.cover_shift_id,
        repay_shift_id=row.repay_shift_id,
        repay_date=row.repay_shift.date if row.repay_shift_id and row.repay_shift else None,
        status=row.status,
        reason=row.reason if chief else None,
        note=row.note if chief else None,
        created_at=row.created_at,
        settled_at=row.settled_at,
        draft=row.draft,
        repay_draft=row.repay_draft,
    )


def _shift_response(db: Session, shift) -> CallShiftResponse | None:
    if shift is None:
        return None
    return CallShiftResponse.build(
        shift,
        crud_call.get_shift_type(db, shift.shift_type_id),
        crud_fellows.get_fellow_by_id(db, shift.fellow_id),
    )


def _payback(db: Session, payback_id: str, *, owed: bool):
    row = crud_paybacks.get_payback(db, payback_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Payback not found")
    if (row.status == crud_paybacks.OWED) != owed:
        raise HTTPException(
            status_code=409,
            detail="That payback is already settled" if owed else "That payback is still owed")
    return row


def _check_receiver(db: Session, shift, fellow_id: str,
                    request: CoverRequest | PaybackApplyRequest) -> list[dict]:
    """The same checks as approving a swap onto this fellow. Returns what the
    chief should know about it anyway."""
    one = crud_settings.trainee_words(db)["one"]
    if crud_call.shift_exists(db, shift.date, shift.shift_type_id, fellow_id):
        raise HTTPException(
            status_code=409, detail=f"That {one} already has this shift type on this date")
    off = crud_requests.approved_unavailable(db, shift.date, shift.date)
    if (fellow_id, shift.date) in off and not request.override_time_off:
        raise HTTPException(
            status_code=409,
            detail=f"That {one} has approved time off on that date; "
                   "resend with override_time_off to do it anyway")
    refuse_ineligible(db, fellow_id, shift, request.override_eligibility)
    slot = (shift.date, crud_call.get_shift_type(db, shift.shift_type_id).key)
    return call_context.receiving_warnings(db, fellow_id, [slot])[slot]


# ── Cover ─────────────────────────────────────────────
@router.post("/shifts/{shift_id}/cover", response_model=PaybackChangeResponse)
def record_cover(shift_id: str, request: CoverRequest, db: Session = Depends(get_db)):
    shift = crud_call.get_shift(db, shift_id)
    if not shift:
        raise HTTPException(status_code=404, detail="Shift not found")
    coverer = active_fellow(db, request.coverer_fellow_id)
    if str(coverer.id) == str(shift.fellow_id):
        one = crud_settings.trainee_words(db)["one"]
        raise HTTPException(status_code=422, detail=f"That {one} already holds this shift")
    if not request.payback_owed and crud_paybacks.is_tied(db, shift):
        raise HTTPException(
            status_code=409,
            detail="This shift is already part of a cover or payback, so covering it "
                   "must be recorded as owed")
    warnings = _check_receiver(db, shift, str(coverer.id), request)
    row = crud_paybacks.record_cover(
        db, shift, str(coverer.id), payback_owed=request.payback_owed,
        reason=request.reason, note=request.note)
    return PaybackChangeResponse(
        payback=_payback_response(row) if row else None,
        shift=_shift_response(db, shift), warnings=warnings)


# ── Ledger ────────────────────────────────────────────
@router.get("/paybacks", response_model=PaybackListResponse)
def list_paybacks(
    request: Request,
    status: str | None = None,
    fellow_id: str | None = None,
    db: Session = Depends(get_db),
):
    if status is not None and status not in PAYBACK_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {PAYBACK_STATUSES}")
    chief = request_role(request) == CHIEF
    people = {str(f.id): f.name for f in crud_call.active_fellows(db)}
    owes, is_owed = {}, {}
    # The balances always cover every open debt, whatever the list is filtered by.
    for row in crud_paybacks.list_paybacks(db, status=crud_paybacks.OWED):
        for person, side in ((row.debtor, owes), (row.creditor, is_owed)):
            people.setdefault(str(person.id), person.name)  # may have left since
            side.setdefault(str(person.id), Counter())[_type_key(row)] += 1
    return PaybackListResponse(
        paybacks=[_payback_response(row, chief)
                  for row in crud_paybacks.list_paybacks(db, status, fellow_id)],
        balances=[
            PaybackBalance(
                fellow_id=fid, name=name,
                owes=dict(sorted(owes.get(fid, {}).items())),
                owes_total=sum(owes.get(fid, {}).values()),
                is_owed=dict(sorted(is_owed.get(fid, {}).items())),
                is_owed_total=sum(is_owed.get(fid, {}).values()),
            )
            for fid, name in sorted(people.items(), key=lambda item: item[1])
        ],
    )


@router.get("/paybacks/{payback_id}/options", response_model=PaybackOptionsResponse)
def payback_options(payback_id: str, all_types: bool = False, db: Session = Depends(get_db)):
    """The creditor's upcoming shifts the debtor could work. Chief only.

    The same shift type as the covered one, unless ``all_types`` is set.
    """
    row = _payback(db, payback_id, owed=True)
    found = [
        (shift, type_row, fellow)
        for shift, type_row, fellow in crud_call.list_shift_rows(db, clock.today(), None)
        if str(shift.fellow_id) == str(row.creditor_fellow_id)
        and (all_types or shift.shift_type_id == row.covered_type_id)
        and not crud_paybacks.is_tied(db, shift)
        and not crud_call.shift_exists(db, shift.date, shift.shift_type_id, row.debtor_fellow_id)
    ]
    if not found:
        return PaybackOptionsResponse(options=[])
    days = [shift.date for shift, _, _ in found]
    warnings = call_context.receiving_warnings(
        db, str(row.debtor_fellow_id), [(shift.date, type_row.key) for shift, type_row, _ in found])
    pools = crud_pools.load_pools(db)
    off = crud_requests.approved_unavailable(db, min(days), max(days))
    return PaybackOptionsResponse(options=[
        PaybackOption(
            shift=CallShiftResponse.build(shift, type_row, fellow),
            same_type=shift.shift_type_id == row.covered_type_id,
            debtor_time_off=(str(row.debtor_fellow_id), shift.date) in off,
            debtor_eligible=pools.allows(str(row.debtor_fellow_id), type_row.key, shift.date),
            warnings=warnings[shift.date, type_row.key],
        )
        for shift, type_row, fellow in found
    ])


@router.post("/paybacks/{payback_id}/apply", response_model=PaybackChangeResponse)
def apply_payback(payback_id: str, request: PaybackApplyRequest, db: Session = Depends(get_db)):
    """Move one of the creditor's upcoming shifts to the debtor."""
    row = _payback(db, payback_id, owed=True)
    shift = crud_call.get_shift(db, request.shift_id)
    if not shift:
        raise HTTPException(status_code=404, detail="Shift not found")
    if str(shift.fellow_id) != str(row.creditor_fellow_id):
        raise HTTPException(status_code=409, detail="That shift does not belong to the creditor")
    if crud_paybacks.is_tied(db, shift):
        raise HTTPException(
            status_code=409, detail="That shift is already part of a cover or payback")
    if shift.date < clock.today():
        raise HTTPException(
            status_code=422,
            detail="That shift is in the past. Mark the payback repaid without a shift instead")
    if shift.shift_type_id != row.covered_type_id and not request.override_shift_type:
        raise HTTPException(
            status_code=409,
            detail="A payback uses the same shift type as the cover; "
                   "resend with override_shift_type to use this one anyway")
    debtor = crud_fellows.get_fellow_by_id(db, row.debtor_fellow_id)
    if debtor.role != "fellow" or not debtor.active:
        one = crud_settings.trainee_words(db)["one"]
        raise HTTPException(status_code=409, detail=f"The debtor is no longer an active {one}")
    warnings = _check_receiver(db, shift, str(debtor.id), request)
    row = crud_paybacks.settle(db, row, crud_paybacks.REPAID, shift)
    return PaybackChangeResponse(
        payback=_payback_response(row), shift=_shift_response(db, shift), warnings=warnings)


@router.post("/paybacks/{payback_id}/repaid", response_model=PaybackChangeResponse)
def mark_repaid(payback_id: str, db: Session = Depends(get_db)):
    """Repaid outside the app, or by a shift that is already worked."""
    row = crud_paybacks.settle(db, _payback(db, payback_id, owed=True), crud_paybacks.REPAID)
    return PaybackChangeResponse(payback=_payback_response(row))


@router.post("/paybacks/{payback_id}/forgive", response_model=PaybackChangeResponse)
def forgive(payback_id: str, db: Session = Depends(get_db)):
    row = crud_paybacks.settle(db, _payback(db, payback_id, owed=True), crud_paybacks.FORGIVEN)
    return PaybackChangeResponse(payback=_payback_response(row))


_MOVED = ("The shift has changed since, so this cannot be undone. "
          "Undo the later change first")


@router.post("/paybacks/{payback_id}/undo", response_model=PaybackChangeResponse)
def undo_settlement(payback_id: str, db: Session = Depends(get_db)):
    """Repaid or forgiven by mistake: owed again, and the shift goes back."""
    row = _payback(db, payback_id, owed=False)
    shift_id = row.repay_shift_id
    try:
        row = crud_paybacks.reopen(db, row)
    except crud_paybacks.ShiftMoved:
        raise HTTPException(status_code=409, detail=_MOVED)
    shift = crud_call.get_shift(db, shift_id) if shift_id else None
    return PaybackChangeResponse(
        payback=_payback_response(row), shift=_shift_response(db, shift))


@router.post("/paybacks/{payback_id}/undo-cover", response_model=PaybackChangeResponse)
def undo_cover(payback_id: str, db: Session = Depends(get_db)):
    """Covered by mistake: the shift returns to its fellow and the debt is deleted."""
    row = _payback(db, payback_id, owed=True)
    if row.cover_shift_id is None:
        raise HTTPException(
            status_code=409, detail="The covered shift was deleted. Forgive the payback instead")
    try:
        shift = crud_paybacks.undo_cover(db, row)
    except crud_paybacks.ShiftMoved:
        raise HTTPException(status_code=409, detail=_MOVED)
    return PaybackChangeResponse(shift=_shift_response(db, shift))
