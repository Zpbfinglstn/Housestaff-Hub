"""Resource endpoints (spec: phase 5b, prefix /api/resources).

Linked references (title, URL, category). Chief-only writes; fellows may
read. URLs go through ``HttpUrlStr`` (http/https only) and titles/categories
through the strict PHI tier.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from crud import hub as crud_hub
from database import get_db
from schemas import (
    ResourceCreateRequest,
    ResourceListResponse,
    ResourceResponse,
    ResourceUpdateRequest,
)

router = APIRouter()


def _response(row) -> ResourceResponse:
    return ResourceResponse(
        id=str(row.id),
        title=row.title,
        url=row.url,
        category=row.category,
        created_at=row.created_at,
    )


@router.get("", response_model=ResourceListResponse)
def list_resources(db: Session = Depends(get_db)):
    return ResourceListResponse(
        resources=[_response(row) for row in crud_hub.list_resources(db)]
    )


@router.post("", response_model=ResourceResponse, status_code=201)
def create_resource(request: ResourceCreateRequest, db: Session = Depends(get_db)):
    row = crud_hub.create_resource(
        db, title=request.title, url=request.url, category=request.category
    )
    return _response(row)


@router.put("/{resource_id}", response_model=ResourceResponse)
def update_resource(
    resource_id: str, request: ResourceUpdateRequest, db: Session = Depends(get_db)
):
    row = crud_hub.get_resource(db, resource_id)
    if not row:
        raise HTTPException(status_code=404, detail="Resource not found")
    changes = request.model_dump(exclude_unset=True)
    for field in ("title", "url"):
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=422, detail=f"'{field}' cannot be null")
    row = crud_hub.update_resource(db, row, **changes)
    return _response(row)


@router.delete("/{resource_id}")
def delete_resource(resource_id: str, db: Session = Depends(get_db)):
    row = crud_hub.get_resource(db, resource_id)
    if not row:
        raise HTTPException(status_code=404, detail="Resource not found")
    crud_hub.delete_resource(db, row)
    return {"message": "Resource deleted"}