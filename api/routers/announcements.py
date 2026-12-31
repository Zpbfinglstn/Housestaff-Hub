"""Announcement endpoints (spec: phase 5b, prefix /api/announcements).

Chief-only writes (fellows may read). Pinned announcements sort first;
``expires_on`` (inclusive) drops an announcement from the dashboard once
past.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from crud import hub as crud_hub
from database import get_db
from schemas import (
    AnnouncementCreateRequest,
    AnnouncementListResponse,
    AnnouncementResponse,
    AnnouncementUpdateRequest,
)

router = APIRouter()


def _response(row) -> AnnouncementResponse:
    return AnnouncementResponse(
        id=str(row.id),
        title=row.title,
        body=row.body,
        pinned=row.pinned,
        expires_on=row.expires_on,
        created_at=row.created_at,
    )


@router.get("", response_model=AnnouncementListResponse)
def list_announcements(db: Session = Depends(get_db)):
    return AnnouncementListResponse(
        announcements=[_response(row) for row in crud_hub.list_announcements(db)]
    )


@router.post("", response_model=AnnouncementResponse, status_code=201)
def create_announcement(request: AnnouncementCreateRequest, db: Session = Depends(get_db)):
    row = crud_hub.create_announcement(
        db,
        title=request.title,
        body=request.body,
        pinned=request.pinned,
        expires_on=request.expires_on,
    )
    return _response(row)


@router.put("/{announcement_id}", response_model=AnnouncementResponse)
def update_announcement(
    announcement_id: str, request: AnnouncementUpdateRequest, db: Session = Depends(get_db)
):
    row = crud_hub.get_announcement(db, announcement_id)
    if not row:
        raise HTTPException(status_code=404, detail="Announcement not found")
    changes = request.model_dump(exclude_unset=True)
    for field in ("title", "body", "pinned"):
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=422, detail=f"'{field}' cannot be null")
    row = crud_hub.update_announcement(db, row, **changes)
    return _response(row)


@router.delete("/{announcement_id}")
def delete_announcement(announcement_id: str, db: Session = Depends(get_db)):
    row = crud_hub.get_announcement(db, announcement_id)
    if not row:
        raise HTTPException(status_code=404, detail="Announcement not found")
    crud_hub.delete_announcement(db, row)
    return {"message": "Announcement deleted"}