"""Time-off and swap-request endpoints (spec: phase 5, prefix /api/time-off
and /api/swaps).

Trainees may create and cancel requests (the central access policy allowlists
exactly those two route templates per resource): for anybody behind the shared
login, only their own with a login of their own (``require_own``). Deciding is
chief-only. An *approved* time off can only be withdrawn by the
chief — the cancel route is allowlisted for fellows, so that role check lives
in the handler. Approved time off feeds the call router's ``_unavailable``
hook, so the tally warning, autofill and apply all honour it (and stop
honouring it once the request is withdrawn). Every write is audited by the
crud layer.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from crud import call as crud_call
from crud import fellows as crud_fellows
from crud import requests as crud_requests
from crud import settings as crud_settings
from database import get_db
from routers.call import (
    NOT_ELIGIBLE,
    active_fellow,
    is_eligible,
    refuse_ineligible,
    refuse_tied,
)
from schemas import (
    MAX_REQUEST_DAYS,
    SCHEDULING_NOTE,
    CallShiftResponse,
    SwapCreateRequest,
    SwapDecisionRequest,
    SwapListResponse,
    SwapPreviewResponse,
    SwapResponse,
    TallyWarning,
    TimeOffCreateRequest,
    TimeOffDecisionRequest,
    TimeOffDecisionResponse,
    TimeOffListResponse,
    TimeOffResponse,
)
from services import call_context
from services.access_policy import request_role
from services.caller import CHIEF, require_own

time_off_router = APIRouter()
swap_router = APIRouter()


def _pending_or_404(row, kind: str):
    if row is None:
        raise HTTPException(status_code=404, detail=f"{kind} not found")
    if row.status != "pending":
        raise HTTPException(
            status_code=409, detail="That request is no longer pending"
        )
    return row


def _time_off_response(row, fellow) -> TimeOffResponse:
    return TimeOffResponse(
        id=str(row.id),
        fellow_id=str(fellow.id),
        fellow_name=fellow.name,
        start_date=row.start_date,
        end_date=row.end_date,
        kind=row.kind,
        status=row.status,
        note=row.note,
        created_at=row.created_at,
        decided_at=row.decided_at,
    )


def _swap_response(row, shift, type_row, from_fellow, to_fellow) -> SwapResponse:
    return SwapResponse(
        id=str(row.id),
        shift_id=str(shift.id),
        shift_date=shift.date,
        shift_type_key=type_row.key,
        shift_type_name=type_row.name,
        from_fellow_id=str(from_fellow.id),
        from_fellow_name=from_fellow.name,
        # Null while a give-away waits for the chief to pick a receiver.
        to_fellow_id=str(to_fellow.id) if to_fellow is not None else None,
        to_fellow_name=to_fellow.name if to_fellow is not None else None,
        status=row.status,
        note=row.note,
        created_at=row.created_at,
        decided_at=row.decided_at,
        draft=row.draft,
    )


def _check_span(start, end) -> None:
    """Inclusive span rules: end on/after start, at most 366 days."""
    if end < start:
        raise HTTPException(
            status_code=422, detail="end_date must be on or after start_date"
        )
    if (end - start).days + 1 > MAX_REQUEST_DAYS:
        raise HTTPException(
            status_code=422, detail=f"a request may span at most {MAX_REQUEST_DAYS} days"
        )


# ── Time off ──────────────────────────────────────────
@time_off_router.get("", response_model=TimeOffListResponse)
def list_time_off(
    fellow_id: str | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
):
    return TimeOffListResponse(
        time_off=[_time_off_response(row, fellow)
                  for row, fellow in crud_requests.list_time_off(db, fellow_id, status)]
    )


@time_off_router.post("", response_model=TimeOffResponse, status_code=201)
def create_time_off(body: TimeOffCreateRequest, request: Request, db: Session = Depends(get_db)):
    require_own(request, body.fellow_id)
    active_fellow(db, body.fellow_id)
    _check_span(body.start_date, body.end_date)
    row = crud_requests.create_time_off(
        db,
        fellow_id=body.fellow_id,
        start_date=body.start_date,
        end_date=body.end_date,
        kind=body.kind or "other",
        note=body.note,
    )
    fellow = crud_fellows.get_fellow_by_id(db, row.fellow_id)
    return _time_off_response(row, fellow)


@time_off_router.post("/{request_id}/decide", response_model=TimeOffDecisionResponse)
def decide_time_off(
    request_id: str, request: TimeOffDecisionRequest, db: Session = Depends(get_db)
):
    """Chief decides; an approval also lists the shifts that fall inside."""
    if request.decision not in ("approved", "denied"):
        raise HTTPException(status_code=422, detail="decision must be approved or denied")
    row = _pending_or_404(crud_requests.get_time_off(db, request_id), "Time-off request")
    row = crud_requests.decide_time_off(
        db, row, status=request.decision, decided_at=datetime.utcnow()
    )
    fellow = crud_fellows.get_fellow_by_id(db, row.fellow_id)
    conflicts = []
    if row.status == "approved":
        for shift, type_row, shift_fellow in crud_call.list_shift_rows(
            db, row.start_date, row.end_date
        ):
            if str(shift.fellow_id) == str(row.fellow_id):
                conflicts.append(CallShiftResponse.build(shift, type_row, shift_fellow))
    return TimeOffDecisionResponse(
        request=_time_off_response(row, fellow), conflicts=conflicts
    )


@time_off_router.post("/{request_id}/cancel", response_model=TimeOffResponse)
def cancel_time_off(request_id: str, request: Request, db: Session = Depends(get_db)):
    """Cancel a pending request; the chief may also withdraw an approved one.

    The route is on the fellow write allowlist (fellows share one login), so
    the role check for withdrawing an approval happens here: a fellow gets
    403, and the dates stop counting as unavailable everywhere at once.
    """
    row = crud_requests.get_time_off(db, request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Time-off request not found")
    require_own(request, row.fellow_id)
    if row.status == "approved" and request_role(request) != CHIEF:
        raise HTTPException(
            status_code=403, detail="Only a chief can withdraw an approved request"
        )
    if row.status not in ("pending", "approved"):
        raise HTTPException(
            status_code=409, detail="That request is no longer pending"
        )
    row = crud_requests.cancel_time_off(db, row, decided_at=datetime.utcnow())
    fellow = crud_fellows.get_fellow_by_id(db, row.fellow_id)
    return _time_off_response(row, fellow)


# ── Swap requests ─────────────────────────────────────
@swap_router.get("", response_model=SwapListResponse)
def list_swaps(
    status: str | None = None,
    shift_id: str | None = None,
    db: Session = Depends(get_db),
):
    return SwapListResponse(
        swaps=[
            _swap_response(row, shift, type_row, from_fellow, to_fellow)
            for row, shift, type_row, from_fellow, to_fellow
            in crud_requests.list_swap_requests(db, status, shift_id)
        ]
    )


@swap_router.get("/{request_id}/preview", response_model=SwapPreviewResponse)
def preview_swap_request(request_id: str, to_fellow_id: str | None = None,
                         db: Session = Depends(get_db)):
    """Chief-only: the scheduling checks approving this swap would add.

    The pure rules in services/call_logic run over the receiving fellow's
    whole schedule with and without the reassigned shift, so only *new*
    warnings are reported — neighbours outside the month and across the
    academic-year boundary included — plus an exempt rotation or no-call
    session on that date. A give-away is previewed for the receiver named
    in ``to_fellow_id``; the warnings are the same ones a normal swap gets.
    A warning, never a block: deciding re-validates, and approved time off and
    a level or group that may not take the shift have their own override flow.
    """
    row = crud_requests.get_swap_request(db, request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Swap request not found")
    row, shift, type_row, _from_fellow, to_fellow = crud_requests.get_swap_with_context(
        db, row.id
    )
    if to_fellow_id:
        to_fellow = active_fellow(db, to_fellow_id)
    elif to_fellow is None:
        raise HTTPException(
            status_code=422,
            detail="That give-away has no receiver yet; send to_fellow_id to preview one",
        )
    slot = (shift.date, type_row.key)
    warnings = call_context.receiving_warnings(db, str(to_fellow.id), [slot])[slot]
    return SwapPreviewResponse(
        request_id=str(row.id),
        fellow_id=str(to_fellow.id),
        fellow_name=to_fellow.name,
        shift_date=shift.date,
        shift_type_key=type_row.key,
        shift_type_name=type_row.name,
        warnings=[TallyWarning(**w) for w in warnings],
        note=SCHEDULING_NOTE,
    )


@swap_router.post("", response_model=SwapResponse, status_code=201)
def create_swap_request(body: SwapCreateRequest, request: Request, db: Session = Depends(get_db)):
    """Create a swap, or a give-away when ``to_fellow_id`` is left out.

    The route is on the fellow write allowlist, so a fellow can post a
    give-away for a shift they hold; the chief picks the receiver when
    approving (spec B.7). Everything else is the normal swap's validation.
    Only a chief may ask for somebody whose level or group may not take it.
    """
    shift = crud_call.get_shift(db, body.shift_id)
    if not shift:
        raise HTTPException(status_code=404, detail="Shift not found")
    require_own(request, shift.fellow_id)
    to_fellow = (
        active_fellow(db, body.to_fellow_id) if body.to_fellow_id else None
    )
    from_fellow = crud_fellows.get_fellow_by_id(db, shift.fellow_id)
    refuse_tied(db, shift)
    if to_fellow is not None and str(to_fellow.id) == str(shift.fellow_id):
        one = crud_settings.trainee_words(db)["one"]
        raise HTTPException(
            status_code=422, detail=f"That {one} already holds this shift"
        )
    if (to_fellow is not None and request_role(request) != CHIEF
            and not is_eligible(db, to_fellow.id, shift)):
        raise HTTPException(status_code=422, detail=NOT_ELIGIBLE)
    if crud_requests.pending_swap_for_shift(db, shift.id):
        raise HTTPException(
            status_code=409, detail="That shift already has a pending swap request"
        )
    row = crud_requests.create_swap_request(
        db,
        shift_id=shift.id,
        from_fellow_id=shift.fellow_id,
        to_fellow_id=to_fellow.id if to_fellow is not None else None,
        note=body.note,
    )
    return _swap_response(row, shift, crud_call.get_shift_type(db, shift.shift_type_id),
                          from_fellow, to_fellow)


@swap_router.post("/{request_id}/decide", response_model=SwapResponse)
def decide_swap_request(
    request_id: str, request: SwapDecisionRequest, db: Session = Depends(get_db)
):
    """Chief decides; approval reassigns the shift after re-validating it.

    The schedule may have moved on since the request was made, so every
    precondition is checked again here: the shift still exists and still
    belongs to the requesting fellow, the target is still an active fellow,
    the target does not already hold that shift, and the target has no
    approved time off on the shift date and may take the shift by level and
    group (both unless explicitly overridden).

    A give-away (no stored receiver) needs ``to_fellow_id`` in this body; the
    same checks run against that fellow. ``create_payback`` is give-away only:
    the giver ends up owing the receiver one of the same shift type, through
    the ledger's own payback logic.
    """
    if request.decision not in ("approved", "denied"):
        raise HTTPException(status_code=422, detail="decision must be approved or denied")
    row = _pending_or_404(crud_requests.get_swap_request(db, request_id), "Swap request")
    now = datetime.utcnow()
    if request.decision == "denied":
        row = crud_requests.decide_swap_request(db, row, status="denied", decided_at=now)
    else:
        shift = crud_call.get_shift(db, row.shift_id)
        if not shift:
            raise HTTPException(status_code=409, detail="That shift no longer exists")
        if str(shift.fellow_id) != str(row.from_fellow_id):
            raise HTTPException(
                status_code=409,
                detail="That shift belongs to someone else now; the request is stale",
            )
        refuse_tied(db, shift)
        one = crud_settings.trainee_words(db)["one"]
        if row.to_fellow_id is None:
            # Give-away: the chief picks the receiver now.
            if not request.to_fellow_id:
                raise HTTPException(
                    status_code=422,
                    detail="That give-away needs a receiver; send to_fellow_id",
                )
            to_fellow = active_fellow(db, request.to_fellow_id)
        else:
            if request.create_payback:
                raise HTTPException(
                    status_code=422,
                    detail="Only a give-away can create a payback",
                )
            to_fellow = crud_fellows.get_fellow_by_id(db, row.to_fellow_id)
            if not to_fellow or to_fellow.role != "fellow" or not to_fellow.active:
                raise HTTPException(
                    status_code=409, detail=f"The target is no longer an active {one}"
                )
        if crud_call.shift_exists(db, shift.date, shift.shift_type_id, to_fellow.id):
            raise HTTPException(
                status_code=409,
                detail=f"That {one} already has this shift type on this date",
            )
        unavailable = crud_requests.approved_unavailable(db, shift.date, shift.date)
        if (str(to_fellow.id), shift.date) in unavailable and not request.override_time_off:
            raise HTTPException(
                status_code=409,
                detail=f"That {one} has approved time off on that date; "
                       "resend with override_time_off to approve anyway",
            )
        refuse_ineligible(db, to_fellow.id, shift, request.override_eligibility)
        row = crud_requests.decide_swap_request(
            db, row, status="approved", decided_at=now,
            shift=shift, new_fellow_id=to_fellow.id,
            create_payback=row.to_fellow_id is None and request.create_payback,
        )
    row2, shift, type_row, from_fellow, to_fellow = crud_requests.get_swap_with_context(
        db, row.id
    )
    return _swap_response(row2, shift, type_row, from_fellow, to_fellow)


@swap_router.post("/{request_id}/cancel", response_model=SwapResponse)
def cancel_swap_request(request_id: str, request: Request, db: Session = Depends(get_db)):
    row = crud_requests.get_swap_request(db, request_id)
    if row is not None:
        require_own(request, row.from_fellow_id)
    _pending_or_404(row, "Swap request")
    row = crud_requests.decide_swap_request(
        db, row, status="cancelled", decided_at=datetime.utcnow()
    )
    row2, shift, type_row, from_fellow, to_fellow = crud_requests.get_swap_with_context(
        db, row.id
    )
    return _swap_response(row2, shift, type_row, from_fellow, to_fellow)