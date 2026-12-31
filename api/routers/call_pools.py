"""Trainee groups, who may take what, and open places (prefix /api/call).

Everyone may read all of it; the writes are chief-only by the access policy.
Nothing here is dated call data except the coverage, whose shifts go through
the draft filter: for a fellow a draft month looks like an empty one.
"""

import json
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from crud import call as crud_call
from crud import call_pools as crud_pools
from crud import fellows as crud_fellows
from crud import requests as crud_requests
from database import get_db
from schemas import (
    CallDate,
    CoverageCell,
    CoverageDay,
    CoverageResponse,
    GroupCreateRequest,
    GroupListResponse,
    GroupMember,
    GroupResponse,
    GroupUpdateRequest,
    PoolListResponse,
    PoolPerson,
    PoolResponse,
)
from services import call_context, call_logic, clock
from services.people import is_trainee

router = APIRouter()


# ── Groups ────────────────────────────────────────────
def _responses(db: Session, groups) -> list[GroupResponse]:
    pools, today = crud_pools.load_pools(db), clock.today()
    active = [str(person.id) for person in crud_call.active_fellows(db)]
    return [
        GroupResponse(
            id=str(group.id), name=group.name, color=group.color,
            levels=json.loads(group.levels),
            members=[GroupMember.model_construct(
                fellow_id=m.fellow_id, start_date=m.start_date, end_date=m.end_date)
                for m in group.members],
            fellow_ids=[fid for fid in active if fid in pools.members(str(group.id), today)],
            shift_type_keys=[row.key for row in crud_pools.types_using(db, str(group.id))])
        for group in groups
    ]


def _group(db: Session, group_id: str):
    group = crud_pools.get_group(db, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    return group


def _checked(db: Session, body, group_id: str | None = None) -> dict:
    """What to save. Two stretches of one person may not overlap."""
    changes = body.model_dump(exclude_unset=group_id is not None)
    for field in ("name", "levels", "members"):
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=422, detail=f"'{field}' cannot be null")
    if "name" in changes:
        changes["name"] = " ".join(changes["name"].split())
        if not changes["name"]:
            raise HTTPException(status_code=422, detail="The name is empty")
        if crud_pools.name_taken(db, changes["name"], group_id):
            raise HTTPException(status_code=409, detail="A group with that name already exists")
    known = {str(person.id): person for person in crud_fellows.list_fellows(db)}
    stretches = {}
    for member in changes.get("members", []):
        person = known.get(member["fellow_id"])
        if person is None:
            raise HTTPException(status_code=404, detail="Person not found")
        if not is_trainee(person):
            raise HTTPException(status_code=422, detail=f"{person.name} is not a trainee")
        stretches.setdefault(person.name, []).append(
            (member["start_date"] or call_logic.EARLIEST, member["end_date"] or call_logic.LATEST))
    for name, spans in stretches.items():
        spans.sort()
        if any(later[0] <= earlier[1] for earlier, later in zip(spans, spans[1:])):
            raise HTTPException(status_code=422, detail=f"{name} is listed twice for the same days")
    return changes


@router.get("/groups", response_model=GroupListResponse)
def list_groups(db: Session = Depends(get_db)):
    return GroupListResponse(groups=_responses(db, crud_pools.list_groups(db)))


@router.post("/groups", response_model=GroupResponse, status_code=201)
def create_group(request: GroupCreateRequest, db: Session = Depends(get_db)):
    return _responses(db, [crud_pools.save_group(db, None, _checked(db, request))])[0]


@router.put("/groups/{group_id}", response_model=GroupResponse)
def update_group(group_id: str, request: GroupUpdateRequest, db: Session = Depends(get_db)):
    group = _group(db, group_id)
    changes = _checked(db, request, group_id)
    if changes:
        group = crud_pools.save_group(db, group, changes)
    return _responses(db, [group])[0]


@router.delete("/groups/{group_id}")
def delete_group(group_id: str, db: Session = Depends(get_db)):
    """Refused while a shift type names it: without the group nobody could take
    those shifts, and the fair shares of the past would change."""
    group = _group(db, group_id)
    using = crud_pools.types_using(db, group_id)
    if using:
        names = ", ".join(row.name for row in using)
        raise HTTPException(
            status_code=409,
            detail=f"This group decides, or did earlier, who takes: {names}. "
                   "It has to stay, but it can be emptied or renamed")
    crud_pools.delete_group(db, group)
    return {"message": "Group deleted"}


# ── Who may take what ─────────────────────────────────
@router.get("/pools", response_model=PoolListResponse)
def list_pools(date: CallDate | None = None, db: Session = Depends(get_db)):
    """On one date (default today): for the person pickers, and to check a set-up."""
    day = date or clock.today()
    pools, fellows = crud_pools.load_pools(db), crud_call.active_fellows(db)
    ids = [str(person.id) for person in fellows]
    off = crud_requests.approved_unavailable(db, day, day)
    blocks = call_context.rotation_blocks(db, day, day)
    found, placed = [], set()
    for row in crud_call.list_shift_types(db):
        if not row.active:
            continue
        may = [fid for fid in ids if pools.allows(fid, row.key, day)]
        placed.update(may)
        found.append(PoolResponse(
            shift_type_id=str(row.id), shift_type_key=row.key, people_needed=row.people_needed,
            limited=pools.eligible(row.key, day) is not None, fellow_ids=may,
            too_few=len(may) < row.people_needed))
    return PoolListResponse(
        date=day,
        shift_types=found,
        people=[PoolPerson(
            fellow_id=fid, name=person.name, level=pools.level(fid, day),
            group_ids=pools.groups_of(fid, day), time_off=(fid, day) in off,
            exempt=(fid, day) in blocks.exempt, no_call=(fid, day) in blocks.no_call)
            for fid, person in zip(ids, fellows)],
        without_shift_type=[fid for fid in ids if fid not in placed],
    )


@router.get("/coverage", response_model=CoverageResponse)
def coverage(start: CallDate, end: CallDate, db: Session = Depends(get_db)):
    """Needed and assigned per day and shift type, for a calendar of many people."""
    if start > end:
        raise HTTPException(status_code=422, detail="start must be on or before end")
    if (end - start).days >= call_logic.MAX_AUTOFILL_DAYS:
        raise HTTPException(
            status_code=422,
            detail=f"Coverage is shown for at most {call_logic.MAX_AUTOFILL_DAYS} days at a time")
    holidays, assigned = crud_call.holiday_dates(db), {}
    for day, key, *_ in crud_call.shift_facts(db, start, end):
        assigned[day, key] = assigned.get((day, key), 0) + 1
    types, days, missing = crud_call.list_shift_types(db), [], 0
    for offset in range((end - start).days + 1):
        day, cells = start + timedelta(days=offset), []
        for row in types:
            applies = row.active and call_logic.type_applies(row.days, day, holidays)
            needed, there = row.people_needed if applies else 0, assigned.get((day, row.key), 0)
            if needed or there:
                cells.append(CoverageCell(shift_type_key=row.key, needed=needed, assigned=there,
                                          open=max(0, needed - there)))
        missing += sum(cell.open for cell in cells)
        days.append(CoverageDay(date=day, shift_types=cells))
    return CoverageResponse(start=start, end=end, open_total=missing, days=days)
