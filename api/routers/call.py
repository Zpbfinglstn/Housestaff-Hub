"""Call and weekend scheduling endpoints (spec: phase 4, prefix /api/call).

Writes are chief-only: nothing here is added to FELLOW_WRITE_ROUTES, so the
central access policy refuses fellows automatically. Fellows may read call
data. The router stays thin: rows are loaded here, the arithmetic lives in
``services/call_logic.py`` (pure, no DB), and every write is audited by the
crud layer.
"""

import csv
import io
from collections import Counter
from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from crud import call as crud_call
from crud import call_months as crud_months
from crud import call_pools as crud_pools
from crud import call_rules as crud_rules
from crud import fellows as crud_fellows
from crud import paybacks as crud_paybacks
from crud import settings as crud_settings
from database import get_db
from schemas import (
    SCHEDULING_NOTE,
    AutofillApplyRequest,
    AutofillApplyResponse,
    AutofillBalance,
    AutofillProposal,
    AutofillRequest,
    AutofillResponse,
    AutofillRunListResponse,
    AutofillRunResponse,
    AutofillUndoKept,
    AutofillUndoResponse,
    BrokenPreference,
    CallDate,
    CallMonthRef,
    CallShiftCreateRequest,
    CallShiftListResponse,
    CallShiftResponse,
    CallShiftSaveResponse,
    CallShiftUpdateRequest,
    FellowTally,
    HolidayAddResponse,
    HolidayListResponse,
    HolidayResponse,
    ImportResponse,
    RelaxedSlot,
    RepeatedHoliday,
    RotationCoverage,
    ShiftTypeCreateRequest,
    ShiftTypeListResponse,
    ShiftTypeResponse,
    ShiftTypeRuleResponse,
    ShiftTypeUpdateRequest,
    TallyGroupSummary,
    TallyLevelSummary,
    TallyResponse,
    TallySummary,
    TallyWarning,
    UnmetSlot,
    UnscheduledFellow,
)
from services import call_context, call_logic, call_pools, call_rules, clock, drafts, phi_guard
from services.uploads import iter_capped

router = APIRouter()

_MAX_CSV_BYTES = 2 * 1024 * 1024

# The tally is a fairness aid for the chief, never a compliance verdict.
_TALLY_NOTE = SCHEDULING_NOTE


def _check_range(start: date | None, end: date | None) -> None:
    if start and end and start > end:
        raise HTTPException(status_code=422, detail="start must be on or before end")


def active_fellow(db: Session, fellow_id: str):
    """The person must exist and be an active fellow — only they take call."""
    fellow = crud_fellows.get_fellow_by_id(db, fellow_id)
    if not fellow:
        raise HTTPException(
            status_code=404, detail=f"Person with id '{fellow_id}' not found"
        )
    if fellow.role != "fellow" or not fellow.active:
        many = crud_settings.trainee_words(db)["many"]
        raise HTTPException(status_code=422, detail=f"Only active {many} take call")
    return fellow


def _shift_type(db: Session, shift_type_id: str):
    row = crud_call.get_shift_type(db, shift_type_id)
    if not row:
        raise HTTPException(status_code=404, detail="Shift type not found")
    return row


def refuse_tied(db: Session, shift) -> None:
    """A cover or payback has fixed who works a shift and whom it counts for."""
    if crud_paybacks.is_tied(db, shift):
        raise HTTPException(
            status_code=409,
            detail="This shift is part of a cover or payback. Undo that first, "
                   "or record a new cover",
        )


NOT_ELIGIBLE = "This person's level or group may not take this shift"


def is_eligible(db: Session, fellow_id: str, shift) -> bool:
    """By the level and the groups on the date of the shift."""
    type_row = crud_call.get_shift_type(db, shift.shift_type_id)
    return crud_pools.load_pools(db).allows(str(fellow_id), type_row.key, shift.date)


def refuse_ineligible(db: Session, fellow_id: str, shift, override: bool) -> None:
    """Handing a shift over goes past this only if the chief says so."""
    if not override and not is_eligible(db, fellow_id, shift):
        raise HTTPException(
            status_code=409,
            detail=f"{NOT_ELIGIBLE}; resend with override_eligibility to do it anyway")


def _save_response(db: Session, shift, type_row, fellow) -> CallShiftSaveResponse:
    blocks = call_context.rotation_blocks(db, shift.date, shift.date)
    return CallShiftSaveResponse.build(
        shift, type_row, fellow,
        warnings=call_logic.blocked_warnings(
            str(fellow.id), [shift.date], blocks.exempt, blocks.no_call)
        + call_logic.eligibility_warnings(
            str(fellow.id), [(shift.date, type_row.key)], crud_pools.load_pools(db)),
    )


def _unavailable(db: Session, start: date, end: date) -> frozenset:
    """``(fellow_id, date)`` pairs of approved time off in the range.

    The single hook for phase 5: the tally warning, autofill and apply all
    read it, so an approved absence is honoured everywhere at once.
    """
    from crud import requests as crud_requests

    return frozenset(crud_requests.approved_unavailable(db, start, end))


def _nearby_triples(db: Session, start: date, end: date) -> list[tuple]:
    """Shifts just outside the range, which can break a spacing rule inside it."""
    pad = timedelta(days=call_logic.NEARBY_DAYS)
    return [
        tuple(row) for row in crud_call.shift_facts(db, start - pad, end + pad)
        if not start <= row[0] <= end
    ]


def _drafts_among(db: Session, months) -> list[CallMonthRef]:
    return [CallMonthRef(year=year, month=month)
            for year, month in sorted(crud_months.draft_months(db) & set(months))]


def _summary(rows: list[FellowTally]) -> dict:
    """``TallySummary`` of these people."""
    def mean(field):
        return round(sum(getattr(row, field) for row in rows) / len(rows), 2)

    deltas = [row.delta_from_expected for row in rows]
    return {"people": len(rows), "mean_points": mean("weighted_points"),
            "mean_expected": mean("expected_points"),
            "mean_weekend_shifts": mean("weekend_shifts"),
            "mean_holiday_shifts": mean("holiday_shifts"),
            "lowest_delta": min(deltas), "highest_delta": max(deltas)}


def _tally_payload(db: Session, start: date, end: date, extra=(),
                   group_id: str | None = None, level: int | None = None) -> TallyResponse:
    """The filters only choose which rows are listed: a fair share depends on
    everybody who could have taken the shifts, so it is worked out first."""
    published_only = not drafts.viewer_sees_drafts()
    fellows = crud_call.active_fellows(db)
    ids = [str(f.id) for f in fellows]
    triples = [tuple(row) for row in crud_call.shift_facts(db, start, end)]
    triples += list(extra)
    blocks, pools = call_context.rotation_blocks(db, start, end), crud_pools.load_pools(db)
    as_of = min(max(clock.today(), start), end)
    rows = [
        FellowTally(**{**row, "warnings": [TallyWarning(**w) for w in row["warnings"]]},
                    level=pools.level(row["fellow_id"], as_of),
                    group_ids=pools.groups_of(row["fellow_id"], as_of))
        for row in call_logic.compute_tally(
            ids,
            {str(f.id): f.name for f in fellows},
            triples,
            crud_call.weights_map(db),
            crud_call.holiday_dates(db),
            unavailable=_unavailable(db, start, end),
            nearby=_nearby_triples(db, start, end),
            exempt=blocks.exempt,
            no_call=blocks.no_call,
            make_up_exempt=blocks.make_up_exempt,
            pools=pools,
        )
    ]
    levels = sorted({row.level for row in rows}, key=lambda found: (found is None, found or 0))
    by_group = [(group, [row for row in rows if str(group.id) in row.group_ids])
                for group in crud_pools.list_groups(db)]
    listed = [row for row in rows if (group_id is None or group_id in row.group_ids)
              and (level is None or row.level == level)]
    known = set(ids)
    counted = [(day, key) for day, key, _, credit in map(call_logic.credit_of, triples)
               if credit in known]
    return TallyResponse(
        start=start,
        end=end,
        note=_TALLY_NOTE + (" Counts published months only." if published_only else ""),
        published_only=published_only,
        draft_months=_drafts_among(db, crud_months.months_between(start, end)),
        pooled=call_logic.shut_out(ids, counted, pools),
        as_of=as_of,
        summary=TallySummary(**_summary(listed)) if listed else None,
        by_level=[] if levels in ([], [None]) else [
            TallyLevelSummary(level=found, **_summary([r for r in rows if r.level == found]))
            for found in levels],
        by_group=[TallyGroupSummary(group_id=str(group.id), name=group.name, **_summary(people))
                  for group, people in by_group if people],
        fellows=listed,
    )


# ── Shift types ───────────────────────────────────────
def _shift_type_responses(db: Session, rows) -> list[ShiftTypeResponse]:
    today, rules = clock.today(), crud_pools.rules_by_type(db)
    found = []
    for row in rows:
        own = rules.get(row.id, [])
        now = call_pools.rule_on(map(crud_pools.rule_of, own), today)
        found.append(ShiftTypeResponse(
            id=str(row.id), key=row.key, name=row.name, weight=row.weight, color=row.color,
            days=row.days, active=row.active, people_needed=row.people_needed,
            eligible_levels=sorted(now.levels), eligible_group_ids=sorted(now.groups),
            rules=[ShiftTypeRuleResponse(**facts) for facts in crud_pools.rule_facts(own)]))
    return found


def _known_groups(db: Session, group_ids: list[str]) -> list[str]:
    for group_id in group_ids:
        if not crud_pools.get_group(db, group_id):
            raise HTTPException(status_code=404, detail="Group not found")
    return group_ids


@router.get("/shift-types", response_model=ShiftTypeListResponse)
def list_shift_types(db: Session = Depends(get_db)):
    return ShiftTypeListResponse(
        shift_types=_shift_type_responses(db, crud_call.list_shift_types(db)))


@router.post("/shift-types", response_model=ShiftTypeResponse, status_code=201)
def create_shift_type(request: ShiftTypeCreateRequest, db: Session = Depends(get_db)):
    rule = None
    if request.eligible_levels or request.eligible_group_ids:
        rule = {"levels": request.eligible_levels, "starts_on": None,
                "group_ids": _known_groups(db, request.eligible_group_ids)}
    try:
        row = crud_call.create_shift_type(
            db,
            key=request.key,
            name=request.name,
            weight=request.weight,
            color=request.color,
            days=request.days,
            active=request.active,
            people_needed=request.people_needed,
            rule=rule,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return _shift_type_responses(db, [row])[0]


def _changed_rule(db: Session, row, changes: dict) -> dict | None:
    """Takes the ``eligible_`` fields out of ``changes``; None when they say
    what holds today already."""
    asked = {field: changes.pop(field) for field in
             ("eligible_levels", "eligible_group_ids", "eligible_from") if field in changes}
    today = clock.today()
    now = call_pools.rule_on(
        map(crud_pools.rule_of, crud_pools.rules_by_type(db).get(row.id, [])), today)
    levels = asked.get("eligible_levels", sorted(now.levels))
    group_ids = _known_groups(db, asked.get("eligible_group_ids", sorted(now.groups)))
    same = set(levels) == now.levels and set(group_ids) == now.groups
    if not asked or (same and "eligible_from" not in asked):
        return None
    return {"levels": levels, "group_ids": group_ids,
            "starts_on": asked["eligible_from"] if "eligible_from" in asked
            else crud_pools.default_start(db, row, today)}


@router.put("/shift-types/{shift_type_id}", response_model=ShiftTypeResponse)
def update_shift_type(
    shift_type_id: str, request: ShiftTypeUpdateRequest, db: Session = Depends(get_db)
):
    row = _shift_type(db, shift_type_id)
    changes = request.model_dump(exclude_unset=True)
    # ``color`` may be cleared to NULL; the rest are non-nullable columns.
    for field in ("key", "name", "weight", "days", "active", "people_needed",
                  "eligible_levels", "eligible_group_ids"):
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=422, detail=f"'{field}' cannot be null")
    rule = _changed_rule(db, row, changes)
    try:
        row = crud_call.update_shift_type(db, row, rule=rule, **changes)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return _shift_type_responses(db, [row])[0]


# ── Shifts ────────────────────────────────────────────
def _chosen_shifts(db: Session, start: date | None, end: date | None, shift_type_key: list[str],
                   fellow_id: str | None, group_id: str | None, level: int | None) -> list[tuple]:
    """``list_shift_rows``, only what is asked for. Level and group are those of
    the person who works the shift, on its date."""
    _check_range(start, end)
    if group_id is not None:
        _known_groups(db, [group_id])
    pools = crud_pools.load_pools(db)
    return [
        (shift, type_row, fellow)
        for shift, type_row, fellow in crud_call.list_shift_rows(db, start, end)
        if (not shift_type_key or type_row.key in shift_type_key)
        and (fellow_id is None or fellow.id == fellow_id)
        and (level is None or pools.level(fellow.id, shift.date) == level)
        and (group_id is None or fellow.id in pools.members(group_id, shift.date))
    ]


@router.get("/shifts", response_model=CallShiftListResponse)
def list_shifts(
    start: CallDate | None = None,
    end: CallDate | None = None,
    shift_type_key: list[str] = Query([]),
    fellow_id: str | None = None,
    group_id: str | None = None,
    level: int | None = None,
    db: Session = Depends(get_db),
):
    return CallShiftListResponse(
        shifts=[
            CallShiftResponse.build(shift, type_row, fellow)
            for shift, type_row, fellow in _chosen_shifts(
                db, start, end, shift_type_key, fellow_id, group_id, level)
        ]
    )


@router.post("/shifts", response_model=CallShiftSaveResponse, status_code=201)
def create_shift(request: CallShiftCreateRequest, db: Session = Depends(get_db)):
    type_row = _shift_type(db, request.shift_type_id)
    fellow = active_fellow(db, request.fellow_id)
    if crud_call.shift_exists(db, request.date, type_row.id, fellow.id):
        one = crud_settings.trainee_words(db)["one"]
        raise HTTPException(
            status_code=409,
            detail=f"That {one} already has this shift type on this date",
        )
    shift = crud_call.create_shift(
        db,
        shift_date=request.date,
        shift_type_id=type_row.id,
        fellow_id=fellow.id,
        note=request.note,
    )
    return _save_response(db, shift, type_row, fellow)


@router.put("/shifts/{shift_id}", response_model=CallShiftSaveResponse)
def update_shift(
    shift_id: str, request: CallShiftUpdateRequest, db: Session = Depends(get_db)
):
    shift = crud_call.get_shift(db, shift_id)
    if not shift:
        raise HTTPException(status_code=404, detail="Shift not found")
    changes = request.model_dump(exclude_unset=True)
    # ``note`` may be cleared to NULL; the rest are non-nullable columns.
    for field in ("date", "shift_type_id", "fellow_id"):
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=422, detail=f"'{field}' cannot be null")

    new_date = changes.get("date", shift.date)
    new_type = _shift_type(db, changes["shift_type_id"]) if "shift_type_id" in changes else crud_call.get_shift_type(db, shift.shift_type_id)
    new_fellow = (
        active_fellow(db, changes["fellow_id"])
        if "fellow_id" in changes
        else crud_fellows.get_fellow_by_id(db, shift.fellow_id)
    )
    one = crud_settings.trainee_words(db)["one"]
    if not new_type or not new_fellow:
        raise HTTPException(status_code=404, detail=f"Shift type or {one} not found")
    if (new_date, new_type.id, new_fellow.id) != (shift.date, shift.shift_type_id, shift.fellow_id):
        refuse_tied(db, shift)
    if crud_call.shift_exists(db, new_date, new_type.id, new_fellow.id, exclude_id=shift.id):
        raise HTTPException(
            status_code=409,
            detail=f"That {one} already has this shift type on this date",
        )
    shift = crud_call.update_shift(db, shift, **changes)
    return _save_response(db, shift, new_type, new_fellow)


@router.delete("/shifts/{shift_id}")
def delete_shift(shift_id: str, db: Session = Depends(get_db)):
    shift = crud_call.get_shift(db, shift_id)
    if not shift:
        raise HTTPException(status_code=404, detail="Shift not found")
    crud_call.delete_shift(db, shift)
    return {"message": "Shift deleted"}


# ── Tally ─────────────────────────────────────────────
@router.get("/tally", response_model=TallyResponse)
def get_tally(
    start: CallDate | None = None,
    end: CallDate | None = None,
    group_id: str | None = None,
    level: int | None = None,
    db: Session = Depends(get_db),
):
    """Equity tally; the default range is the academic year containing today."""
    _check_range(start, end)
    if group_id is not None:
        _known_groups(db, [group_id])
    if start is None and end is None:
        start, end = call_logic.academic_year(clock.today())
    elif start is None:
        start = call_logic.academic_year(end)[0]
    elif end is None:
        end = call_logic.academic_year(start)[1]
    return _tally_payload(db, start, end, group_id=group_id, level=level)


# ── Autofill ──────────────────────────────────────────
def _autofill_inputs(db: Session, request: AutofillRequest):
    _check_range(request.start, request.end)
    if (request.end - request.start).days >= call_logic.MAX_AUTOFILL_DAYS:
        raise HTTPException(
            status_code=422,
            detail=f"Autofill covers at most {call_logic.MAX_AUTOFILL_DAYS} days at a time",
        )

    all_types = {row.key: row for row in crud_call.list_shift_types(db)}
    if request.shift_type_keys:
        unknown = [k for k in request.shift_type_keys if k not in all_types]
        if unknown:
            raise HTTPException(
                status_code=404, detail=f"Unknown shift type keys: {', '.join(unknown)}"
            )
        keys = list(dict.fromkeys(request.shift_type_keys))
    else:
        keys = [row.key for row in crud_call.list_shift_types(db) if row.active]
    if not keys:
        raise HTTPException(status_code=422, detail="No shift types to autofill")
    types = [
        {"key": k, "weight": all_types[k].weight, "days": all_types[k].days,
         "needed": all_types[k].people_needed}
        for k in keys
    ]

    if request.fellow_ids:
        candidates = [str(active_fellow(db, fid).id) for fid in request.fellow_ids]
        candidates = list(dict.fromkeys(candidates))
    else:
        candidates = [str(f.id) for f in crud_call.active_fellows(db)]
    if not candidates:
        many = crud_settings.trainee_words(db)["many"]
        raise HTTPException(status_code=422, detail=f"No active {many} to autofill")

    # Historical balance: the academic year containing the start date. The
    # range may run past the academic year's end, so its own shifts are loaded separately.
    ay_start, ay_end = call_logic.academic_year(request.start)
    baseline = [
        tuple(row) for row in crud_call.shift_facts(db, ay_start, ay_end)
        if not request.start <= row[0] <= request.end
    ]
    existing = [tuple(row) for row in crud_call.shift_facts(db, request.start, request.end)]
    nearby = [
        t for t in _nearby_triples(db, request.start, request.end)
        if not ay_start <= t[0] <= ay_end  # those are already in the baseline
    ]
    return types, candidates, baseline, existing, nearby


@router.post("/autofill", response_model=AutofillResponse)
def autofill(request: AutofillRequest, db: Session = Depends(get_db)):
    """Proposal only — nothing is written."""
    types, candidates, baseline, existing, nearby = _autofill_inputs(db, request)
    start, end = request.start, request.end
    time_off = _unavailable(db, start, end)
    # Exempt days before (and after) the range decide what each fellow owes in it.
    year_start, year_end = call_logic.academic_year(start)
    blocks = call_context.rotation_blocks(db, year_start, max(year_end, end))
    no_call = frozenset(pair for pair in blocks.no_call if start <= pair[1] <= end)
    repeats, prior_holidays = call_context.holiday_memory(db, start, end)
    holidays = crud_call.holiday_names(db)
    try:
        result = call_logic.compute_autofill(
            start,
            end,
            types,
            candidates,
            baseline,
            existing,
            set(holidays),
            crud_call.weights_map(db),
            unavailable=time_off | no_call,
            weekend_as_block=request.weekend_as_block,
            nearby=nearby,
            exempt=blocks.exempt,
            make_up_exempt=blocks.make_up_exempt,
            rather_not=crud_rules.preference_pairs(db, start, end),
            repeat_holiday=repeats,
            prior_holidays=prior_holidays,
            pools=crud_pools.load_pools(db),
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    plan = [(a["date"], a["shift_type_key"], a["fellow_id"]) for a in result["assignments"]]
    # The projection counts the proposal on top of what is already stored.
    projected = _tally_payload(db, start, end, extra=plan)
    reasons = call_context.reasons(db, plan, time_off)
    names = {str(f.id): f.name for f in crud_call.active_fellows(db)}

    def days_of(pairs):
        return Counter(fid for fid, day in pairs if start <= day <= end)

    off_days, exempt_days, no_call_days = map(days_of, (time_off, blocks.exempt, no_call))
    return AutofillResponse(
        start=start,
        end=end,
        assignments=[AutofillProposal(**a, reason=reason)
                     for a, reason in zip(result["assignments"], reasons)],
        projected_tally=projected,
        balance=[
            AutofillBalance(
                name=names[b["fellow_id"]],
                time_off_days=off_days[b["fellow_id"]],
                exempt_days=exempt_days[b["fellow_id"]],
                no_call_days=no_call_days[b["fellow_id"]],
                **b,
            )
            for b in result["balance"]
        ],
        unmet=[UnmetSlot(**u) for u in result["unmet"]],
        relaxed=[RelaxedSlot(**r) for r in result["relaxed"]],
        rotation_coverage=_coverage(blocks, candidates, names, start, end),
        broken_preferences=[BrokenPreference(name=names[a["fellow_id"]], **a)
                            for a in result["broken_preferences"]],
        repeated_holidays=[
            RepeatedHoliday(name=names[a["fellow_id"]], holiday=holidays[a["date"]], **a)
            for a in result["repeated_holidays"]],
        months=crud_months.overview(db, start, end),
    )


def _coverage(blocks, candidates, names, start: date, end: date) -> RotationCoverage:
    """Where an exemption could be missed: without a schedule nobody is exempt."""
    if not blocks.active:
        return RotationCoverage()
    uncovered, lacking = call_rules.missing_days(blocks.schedule, candidates, start, end)
    return RotationCoverage(
        rules_active=True,
        uncovered_dates=call_rules.date_ranges(uncovered),
        unmatched_names=list(blocks.schedule.unmatched),
        fellows_without_schedule=[
            UnscheduledFellow(fellow_id=fid, name=names[fid], days=days)
            for fid, days in lacking.items()
        ],
    )


@router.post("/autofill/apply", response_model=AutofillApplyResponse)
def apply_autofill(request: AutofillApplyRequest, db: Session = Depends(get_db)):
    """Write a proposal (validated first; all rows or nothing).

    The schedule may have changed since the proposal was made, so a shift that
    has all its people by now is refused rather than double-booked.
    """
    if not request.assignments:
        raise HTTPException(status_code=422, detail="No assignments to apply")

    type_by_key = {row.key: row for row in crud_call.list_shift_types(db)}
    first = min(a.date for a in request.assignments)
    last = max(a.date for a in request.assignments)
    taken = {}  # (date, type key) -> who has it
    for d, key, worker, _ in crud_call.shift_facts(db, first, last):
        taken.setdefault((d, key), []).append(worker)
    time_off = _unavailable(db, first, last)
    blocks, pools = call_context.rotation_blocks(db, first, last), crud_pools.load_pools(db)
    people = {str(f.id): f for f in crud_call.active_fellows(db)}
    words = crud_settings.trainee_words(db)
    rows, plan, errors = [], [], []
    for index, assignment in enumerate(request.assignments, start=1):
        type_row = type_by_key.get(assignment.shift_type_key)
        if not type_row:
            errors.append(f"row {index}: unknown shift type '{assignment.shift_type_key}'")
            continue
        try:
            fellow = people.get(assignment.fellow_id) or active_fellow(db, assignment.fellow_id)
        except HTTPException as e:
            errors.append(f"row {index}: {e.detail}")
            continue
        there = taken.setdefault((assignment.date, type_row.key), [])
        if len(there) >= type_row.people_needed:
            errors.append(f"row {index}: that shift is already filled")
            continue
        if str(fellow.id) in there:
            errors.append(f"row {index}: that person is on this shift already")
            continue
        if not pools.allows(str(fellow.id), type_row.key, assignment.date):
            errors.append(f"row {index}: that person's level or group may not take this shift")
            continue
        if (str(fellow.id), assignment.date) in time_off:
            errors.append(f"row {index}: that {words['one']} has approved time off")
            continue
        if (str(fellow.id), assignment.date) in blocks.exempt:
            errors.append(f"row {index}: that {words['one']} is on a rotation exempt from this call")
            continue
        if (str(fellow.id), assignment.date) in blocks.no_call:
            errors.append(f"row {index}: that {words['one']} has a no-call session that day")
            continue
        there.append(str(fellow.id))
        plan.append((assignment.date, type_row.key, str(fellow.id)))
        rows.append(
            {
                "date": assignment.date,
                "shift_type_id": type_row.id,
                "fellow_id": fellow.id,
            }
        )
    if errors:
        raise HTTPException(status_code=422, detail="; ".join(errors))

    # Written here from the rows as submitted: the chief may have edited the
    # proposal, and a reason sent along by the client is never trusted.
    for row, reason, span in zip(rows, call_context.reasons(db, plan, time_off),
                                 call_context.reason_spans(db, plan)):
        row["reason"] = reason
        row["reason_from"], row["reason_to"] = span
    filled_months = {(row["date"].year, row["date"].month) for row in rows}
    kept = []
    if request.keep_as_draft:
        try:
            # Committed together with the shifts below.
            kept = crud_months.keep_as_draft(db, filled_months)
        except crud_months.AlreadyPublished as error:
            names = " and ".join(f"{date(year, month, 1):%B %Y}" for year, month in error.months)
            many = crud_settings.trainee_words(db)["Many"]
            raise HTTPException(
                status_code=409,
                detail=f"{many} can already see shifts in {names}. Hide that month as a draft "
                       "on the calendar first, or untick \"Keep as draft\" to let them see the "
                       "new shifts at once",
            )
    # Spec B.8: record the run, write its shifts tagged with the run id, then
    # snapshot what was written so undo can tell untouched from changed.
    run = crud_call.create_run(db, rows, start=first, end=last)
    created = crud_call.bulk_create_shifts(
        db, rows, source="autofill", autofill_run_id=run.id)
    crud_call.snapshot_run(db, run, created)
    crud_months.audit_kept(db, kept)
    type_by_id = {row.id: row for row in type_by_key.values()}
    return AutofillApplyResponse(
        created=len(created),
        shifts=[
            CallShiftResponse.build(
                shift, type_by_id[shift.shift_type_id], people[str(shift.fellow_id)])
            for shift in created
        ],
        run_id=str(run.id),
        draft_months=_drafts_among(db, filled_months),
    )


# ── Auto-fill runs (spec: phase B.8) ─────────────────
@router.get("/autofill/runs", response_model=AutofillRunListResponse)
def list_autofill_runs(db: Session = Depends(get_db)):
    return AutofillRunListResponse(
        runs=[AutofillRunResponse.model_validate(run) for run in crud_call.list_runs(db)]
    )


@router.post("/autofill/runs/{run_id}/undo", response_model=AutofillUndoResponse)
def undo_autofill_run(run_id: str, db: Session = Depends(get_db)):
    """Delete the run's shifts that are untouched since; report the rest.

    Chief-only like every write here. A shift kept because it was reassigned,
    moved, tied to a cover or payback, or already deleted is reported with its
    reason; undoing a run twice is refused.
    """
    run = crud_call.get_run(db, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.undone_at is not None:
        raise HTTPException(status_code=409, detail="This run has already been undone")
    deleted, kept = crud_call.undo_run(db, run)
    return AutofillUndoResponse(
        deleted=deleted,
        kept=[
            AutofillUndoKept(
                shift_id=entry["shift_id"],
                date=entry["date"],
                fellow_name=_fellow_name(db, entry["fellow_id"]),
                reason=entry["reason"],
            )
            for entry in kept
        ],
    )


def _fellow_name(db: Session, fellow_id: str) -> str:
    fellow = crud_fellows.get_fellow_by_id(db, fellow_id)
    return fellow.name if fellow else "Unknown"


# ── Holidays ──────────────────────────────────────────
@router.get("/holidays", response_model=HolidayListResponse)
def list_holidays(db: Session = Depends(get_db)):
    return HolidayListResponse(
        holidays=[HolidayResponse.model_validate(row) for row in crud_call.list_holidays(db)]
    )


@router.post("/holidays/us/{year}", response_model=HolidayAddResponse)
def add_us_holidays(year: int, db: Session = Depends(get_db)):
    if not call_logic.FIRST_YEAR <= year <= call_logic.LAST_YEAR:
        raise HTTPException(
            status_code=422,
            detail=f"year must be between {call_logic.FIRST_YEAR} and {call_logic.LAST_YEAR}",
        )
    added, skipped, rows = crud_call.add_us_holidays(db, year)
    return HolidayAddResponse(
        year=year,
        added=added,
        skipped=skipped,
        holidays=[HolidayResponse(date=row.date, name=row.name) for row in rows],
    )


# ── Import / export ───────────────────────────────────
@router.post("/import", response_model=ImportResponse)
def import_shifts(file: UploadFile = File(...), override_eligibility: bool = False,
                  db: Session = Depends(get_db)):
    """CSV ``date,shift_type,fellow``; all-or-nothing with row errors. The third
    column may carry any of the words a program can use for its trainees.

    A row outside somebody's level or group on that date is an error, or with
    ``override_eligibility`` a warning.
    """
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=415, detail="Only CSV files are accepted")
    # Uploaded file names are user-authored text: strict PHI tier.
    phi_guard.require_clean(file.filename, phi_guard.STRICT)

    raw = b"".join(iter_capped(file, _MAX_CSV_BYTES))
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw.decode("cp1252", errors="replace")

    one = crud_settings.trainee_words(db)["one"]
    parsed, parse_errors = call_logic.parse_call_csv(content, one)
    if parse_errors:
        raise HTTPException(
            status_code=422,
            detail="; ".join(f"row {n}: {msg}" for n, msg in parse_errors),
        )
    # Every CSV cell is user-authored text: strict PHI tier.
    phi_guard.check_all(
        [cell for _, _, type_key, fellow_name in parsed for cell in (type_key, fellow_name)],
        phi_guard.STRICT,
    )

    type_by_key = {row.key: row for row in crud_call.list_shift_types(db)}
    people = {f.name: f for f in crud_call.active_fellows(db)}
    pools = crud_pools.load_pools(db)
    days = [day for _, day, _, _ in parsed]
    stored = {(day, key, worker) for day, key, worker, _ in
              (crud_call.shift_facts(db, min(days), max(days)) if days else [])}
    rows, errors, warnings = [], [], []
    seen = {}  # (date, type, person) -> the row that said it first
    for line_no, day, type_key, fellow_name in parsed:
        type_row = type_by_key.get(type_key)
        if not type_row:
            errors.append(f"row {line_no}: unknown shift type '{type_key}'")
            continue
        fellow = people.get(fellow_name)
        if not fellow:
            errors.append(f"row {line_no}: unknown or inactive {one} '{fellow_name}'")
            continue
        triple = (day, type_row.id, fellow.id)
        # Several people on one shift are fine; the same person twice is a slip.
        if triple in seen:
            errors.append(f"row {line_no}: says the same as row {seen[triple]}; delete one of them")
            continue
        seen[triple] = line_no
        if (day, type_key, str(fellow.id)) in stored:
            errors.append(f"row {line_no}: '{fellow_name}' already has this shift on that date")
            continue
        if not pools.allows(str(fellow.id), type_key, day):
            (warnings if override_eligibility else errors).append(
                f"row {line_no}: level or group of '{fellow_name}' may not take '{type_key}' "
                "on that date")
        rows.append({"date": day, "shift_type_id": type_row.id, "fellow_id": fellow.id})
    if errors:
        raise HTTPException(status_code=422, detail="; ".join(errors))

    crud_call.bulk_create_shifts(db, rows, source="import")
    return ImportResponse(imported=len(rows), warnings=warnings)


@router.get("/export.csv", response_class=Response)
def export_shifts(
    start: CallDate | None = None,
    end: CallDate | None = None,
    shift_type_key: list[str] = Query([]),
    fellow_id: str | None = None,
    group_id: str | None = None,
    level: int | None = None,
    db: Session = Depends(get_db),
):
    """Download every shift as CSV, or those that ``GET /shifts`` would list for
    the same filters; formula-starting cells are neutralised.

    The file name warns the chief when it holds drafts: the columns are the
    ones the import accepts, so there is no room for a marker.
    """
    rows = _chosen_shifts(db, start, end, shift_type_key, fellow_id, group_id, level)
    name = "call-shifts-with-drafts" if any(row[0].draft for row in rows) else "call-shifts"
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["date", "shift_type", crud_settings.trainee_words(db)["one"]])
    for shift, type_row, fellow in rows:
        writer.writerow(
            [
                call_logic.neutralize_cell(shift.date.isoformat()),
                call_logic.neutralize_cell(type_row.key),
                call_logic.neutralize_cell(fellow.name),
            ]
        )
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={name}.csv"},
    )