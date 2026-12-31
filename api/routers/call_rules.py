"""Call rules, rather-not dates and holiday history (prefix /api/call).

Everyone may read all of it. Rules are chief-only. The two preference writes are
on the fellow allowlist in access_policy; with an own login, for oneself only.
"""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from crud import call as crud_call
from crud import call_months as crud_months
from crud import call_rules as crud_rules
from crud import fellows as crud_fellows
from crud import rotations as crud_rotations
from crud import settings as crud_settings
from database import get_db
from routers.call import active_fellow
from schemas import (
    CallDate,
    CallRulesResponse,
    CallRulesUpdateRequest,
    HolidayHistoryEntry,
    HolidayHistoryResponse,
    HolidayHistoryRow,
    HolidayWorker,
    PreferenceCreateRequest,
    PreferenceListResponse,
    PreferenceResponse,
    RotationAliasResponse,
    ScheduleNamesResponse,
)
from services import call_context, call_logic, clock
from services.call_logic import name_key
from services.caller import require_own

router = APIRouter()


def _first_spellings(names) -> list[str]:
    """One entry per name, however it is spaced or capitalised, sorted."""
    found = {}
    for name in names:
        if name_key(name):
            found.setdefault(name_key(name), " ".join(name.split()))
    return [found[key] for key in sorted(found)]


# ── Rules ─────────────────────────────────────────────
def _rules_response(db: Session) -> CallRulesResponse:
    return CallRulesResponse(
        **crud_rules.get_rules(db),
        rotation_aliases=[
            RotationAliasResponse(name=alias.name, fellow_id=str(person.id),
                                  fellow_name=person.name)
            for alias, person in crud_rules.list_aliases(db)
        ],
    )


@router.get("/rules", response_model=CallRulesResponse)
def get_rules(db: Session = Depends(get_db)):
    return _rules_response(db)


@router.put("/rules", response_model=CallRulesResponse)
def update_rules(request: CallRulesUpdateRequest, db: Session = Depends(get_db)):
    # Not exclude_unset: that would also drop the defaults inside each rule.
    changes = {field: value for field, value in request.model_dump().items()
               if field in request.model_fields_set}
    for field, value in changes.items():
        if value is None:
            raise HTTPException(status_code=422, detail=f"'{field}' cannot be null")
    for field in ("exempt_rotations", "rotation_aliases"):
        keys = [name_key(item["name"]) for item in changes.get(field, [])]
        if len(keys) != len(set(keys)):
            raise HTTPException(status_code=422, detail=f"'{field}' lists a name twice")
    if "no_call_sessions" in changes:
        changes["no_call_sessions"] = _first_spellings(changes["no_call_sessions"])
    for alias in changes.get("rotation_aliases", []):
        if not crud_fellows.get_fellow_by_id(db, alias["fellow_id"]):
            raise HTTPException(status_code=404, detail="Alias for a person that does not exist")
    if changes:
        crud_rules.update_rules(db, changes)
    return _rules_response(db)


@router.get("/rules/schedule-names", response_model=ScheduleNamesResponse)
def schedule_names(db: Session = Depends(get_db)):
    """Names in the uploaded schedule, and who in it could not be placed."""
    current = crud_rotations.get_current_schedule(db)
    if current is None:
        return ScheduleNamesResponse(has_schedule=False)
    entries = crud_rotations.load_payload(current)["entries"]
    schedule = call_context.load_schedule(db, entries)
    rotations = _first_spellings(entry.get("rotation") or "" for entry in entries)
    sessions = _first_spellings(
        entry.get(part) or "" for entry in entries for part in ("am", "pm"))
    rules = crud_rules.get_rules(db)
    known_rotations, known_sessions = set(map(name_key, rotations)), set(map(name_key, sessions))
    return ScheduleNamesResponse(
        has_schedule=True,
        start_date=current.start_date,
        end_date=current.end_date,
        rotations=rotations,
        sessions=sessions,
        unmatched_names=list(schedule.unmatched),
        fellows_not_in_schedule=[
            HolidayWorker(fellow_id=str(f.id), name=f.name)
            for f in crud_call.active_fellows(db) if str(f.id) not in schedule.rotations
        ],
        rules_not_in_schedule=(
            [rule["name"] for rule in rules["exempt_rotations"]
             if name_key(rule["name"]) not in known_rotations]
            + [name for name in rules["no_call_sessions"]
               if name_key(name) not in known_sessions]),
    )


# ── Rather-not dates ──────────────────────────────────
def _preference_response(row, fellow) -> PreferenceResponse:
    return PreferenceResponse(
        id=str(row.id), fellow_id=str(fellow.id), fellow_name=fellow.name,
        start_date=row.start_date, end_date=row.end_date, note=row.note,
        created_at=row.created_at,
    )


@router.get("/preferences", response_model=PreferenceListResponse)
def list_preferences(
    fellow_id: str | None = None,
    start: CallDate | None = None,
    end: CallDate | None = None,
    db: Session = Depends(get_db),
):
    return PreferenceListResponse(
        day_cap=crud_rules.get_rules(db)["preference_day_cap"],
        preferences=[_preference_response(row, fellow) for row, fellow
                     in crud_rules.list_preferences(db, fellow_id, start, end)],
    )


@router.post("/preferences", response_model=PreferenceResponse, status_code=201)
def create_preference(body: PreferenceCreateRequest, request: Request,
                      db: Session = Depends(get_db)):
    require_own(request, body.fellow_id)
    fellow = active_fellow(db, body.fellow_id)
    start, end = body.start_date, body.end_date
    if end < start:
        raise HTTPException(status_code=422, detail="end_date must be on or after start_date")
    # Written first and checked after; a refusal rolls it back.
    row = crud_rules.add_preference(
        db, fellow_id=fellow.id, start_date=start, end_date=end, note=body.note)
    if len(crud_rules.list_preferences(db, fellow.id, start, end)) > 1:
        one = crud_settings.trainee_words(db)["one"]
        raise HTTPException(
            status_code=409, detail=f"Some of these dates are already on this {one}'s list")
    cap = crud_rules.get_rules(db)["preference_day_cap"]
    first = start
    while first <= end:  # a request may run across the academic-year boundary
        year_start, year_end = call_logic.academic_year(first)
        days = (min(end, year_end) - first).days + 1
        used = crud_rules.preference_days(db, fellow.id, first) - days
        if used + days > cap:
            raise HTTPException(
                status_code=409,
                detail=f"{used} of {cap} rather-not days are used in the academic year "
                       f"{year_start.year}-{year_end.year}; this would add {days}",
            )
        if year_end >= end:
            break
        first = year_end + timedelta(days=1)
    return _preference_response(crud_rules.keep_preference(db, row), fellow)


@router.delete("/preferences/{preference_id}")
def delete_preference(preference_id: str, request: Request, db: Session = Depends(get_db)):
    row = crud_rules.get_preference(db, preference_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Preference not found")
    require_own(request, row.fellow_id)
    crud_rules.delete_preference(db, row)
    return {"message": "Preference deleted"}


# ── Holiday history ───────────────────────────────────
@router.get("/holiday-history", response_model=HolidayHistoryResponse)
def holiday_history(
    through: int | None = Query(None, ge=call_logic.FIRST_YEAR, le=call_logic.LAST_YEAR),
    years: int = Query(3, ge=1, le=10),
    db: Session = Depends(get_db),
):
    """Who worked each named holiday, per academic year.

    ``through`` is the year the last academic year shown starts (default: the
    current one); ``years`` counts back from it.
    """
    if through is None:
        through = call_logic.academic_year(clock.today())[0].year
    month = call_logic.start_month()
    start, end = date(through - years + 1, month, 1), date(through + 1, month, 1) - timedelta(days=1)
    workers = {}
    for shift, _, fellow in crud_call.list_shift_rows(db, start, end):
        workers.setdefault(shift.date, {})[str(fellow.id)] = fellow.name
    drafts = crud_months.draft_months(db)
    rows = {}
    for day, name in crud_call.holiday_names(db).items():
        if start <= day <= end:
            rows.setdefault(name_key(name), HolidayHistoryRow(name=name, entries=[])).entries.append(
                HolidayHistoryEntry(
                    year=call_logic.academic_year(day)[0].year,
                    date=day,
                    fellows=[HolidayWorker(fellow_id=fid, name=fellow_name) for fid, fellow_name
                             in sorted(workers.get(day, {}).items(), key=lambda item: item[1])],
                    draft=(day.year, day.month) in drafts,
                ))
    # In the order the holidays fall in an academic year, the start month first.
    ordered = sorted(rows.values(), key=lambda row: (
        (row.entries[0].date.month - month) % 12, row.entries[0].date.day, row.name))
    return HolidayHistoryResponse(years=list(range(through - years + 1, through + 1)),
                                  holidays=ordered)
