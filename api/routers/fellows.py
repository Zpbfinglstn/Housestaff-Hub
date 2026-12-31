from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from crud import fellows as crud_fellows
from crud import settings as crud_settings
from database import get_db
from models import Fellow
from schemas import (
    FellowBulkRequest,
    FellowBulkResponse,
    FellowCreateRequest,
    FellowListResponse,
    FellowResponse,
    FellowUpdateRequest,
)
from services import clock, people

router = APIRouter()


def _responses(db: Session, rows: list[Fellow]) -> list[FellowResponse]:
    today, final = clock.today(), crud_settings.get_value(db, "final_training_level")
    return [FellowResponse(
        id=row.id, name=row.name, role=row.role, active=row.active,
        training_year=people.training_level(row, today),
        finishing=people.is_finishing(row, final, today),
        created_at=row.created_at) for row in rows]


def _get(db: Session, fellow_id: str) -> Fellow:
    fellow = crud_fellows.get_fellow_by_id(db, fellow_id)
    if not fellow:
        raise HTTPException(status_code=404, detail="Person not found")
    return fellow


@router.get("", response_model=FellowListResponse)
def list_fellows(
    role: str | None = None,
    db: Session = Depends(get_db),
):
    """List people (all roles by default, or a single role)."""
    return FellowListResponse(fellows=_responses(db, crud_fellows.list_fellows(db, role)))


@router.post("", response_model=FellowResponse, status_code=201)
def create_fellow(
    request: FellowCreateRequest,
    db: Session = Depends(get_db),
):
    try:
        fellow = crud_fellows.create_fellow(
            db, request.name, request.role, request.active, request.training_year
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return _responses(db, [fellow])[0]


@router.post("/bulk", response_model=FellowBulkResponse, status_code=201)
def create_many(body: FellowBulkRequest, db: Session = Depends(get_db)):
    """A whole class at once. Names already on the list are left alone."""
    if not all(person.name.strip() for person in body.people):
        raise HTTPException(status_code=422, detail="One of the names is empty")
    created, already_there = crud_fellows.create_many(
        db, [person.model_dump() for person in body.people])
    return FellowBulkResponse(created=_responses(db, created), already_there=already_there)


@router.put("/{fellow_id}", response_model=FellowResponse)
def update_fellow(
    fellow_id: str,
    request: FellowUpdateRequest,
    db: Session = Depends(get_db),
):
    fellow = _get(db, fellow_id)
    try:
        # exclude_unset keeps an explicit ``null`` (clear the field) apart from
        # an omitted one (leave the field alone).
        fellow = crud_fellows.update_fellow(
            db, fellow, **request.model_dump(exclude_unset=True)
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return _responses(db, [fellow])[0]


@router.delete("/{fellow_id}")
def delete_fellow(
    fellow_id: str,
    db: Session = Depends(get_db),
):
    """Only somebody nothing refers to, added by mistake for example."""
    crud_fellows.delete_fellow(db, _get(db, fellow_id))
    return {"message": "Person deleted"}
