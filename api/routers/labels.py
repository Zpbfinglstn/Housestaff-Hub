from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from crud import labels as crud_labels
from database import get_db
from models import Label
from schemas import (
    LabelBulkDeleteRequest,
    LabelBulkDeleteResponse,
    LabelCreateRequest,
    LabelListResponse,
    LabelResponse,
    LabelSuggestion,
    LabelUpdateRequest,
    StarterSetGroup,
    StarterSetListResponse,
    StarterSetRequest,
    StarterSetResponse,
)
from services import phi_guard, specialty_sets
from services.phi_guard import IdentifierText

router = APIRouter()


def _require_free_name(db: Session, name: str, label_id: str | None = None) -> None:
    taken = db.query(Label).filter(func.lower(Label.name) == name.lower()).first()
    if taken and taken.id != label_id:
        raise HTTPException(status_code=409, detail="A label with that name already exists")


@router.get("", response_model=LabelListResponse)
def get_labels(
    label_type: str | None = None,
    search: IdentifierText | None = None,
    db: Session = Depends(get_db),
):
    labels = crud_labels.list_labels(db, label_type, search)
    # Include article counts
    label_with_counts = crud_labels.get_labels_with_counts(db)
    count_map = {lc["id"]: lc["count"] for lc in label_with_counts}
    
    result = []
    for label in labels:
        result.append(LabelResponse(
            id=str(label.id),
            name=label.name,
            label_type=label.label_type,
            color=label.color,
            article_count=count_map.get(str(label.id), 0),
        ))
    return LabelListResponse(labels=result)


@router.post("", response_model=LabelResponse)
def create_label(
    request: LabelCreateRequest,
    db: Session = Depends(get_db),
):
    name = request.name.strip()
    _require_free_name(db, name)
    label = crud_labels.create_label(db, name, request.color)
    return LabelResponse(
        id=str(label.id),
        name=label.name,
        label_type=label.label_type,
        color=label.color,
        article_count=0,
    )


@router.get("/starter-sets", response_model=StarterSetListResponse)
def list_starter_sets():
    """The specialties to choose from, under ACGME's headings.

    Public: the setup page needs it before anybody can sign in. It reads the data
    files that come with the app and nothing of this install.
    """
    return StarterSetListResponse(
        default=specialty_sets.DEFAULT_SET,
        groups=[StarterSetGroup(heading=heading, specialties=names)
                for heading, names in specialty_sets.headings().items()],
    )


@router.post("/starter-set", response_model=StarterSetResponse)
def apply_starter_set(
    request: StarterSetRequest,
    db: Session = Depends(get_db),
):
    """Add a starter set's missing labels. Chief only; never removes any."""
    added, skipped = crud_labels.apply_starter_set(db, request.set_name)
    return StarterSetResponse(added=added, skipped=skipped)


@router.put("/{label_id}", response_model=LabelResponse)
def update_label(
    label_id: str,
    request: LabelUpdateRequest,
    db: Session = Depends(get_db),
):
    label = crud_labels.get_label(db, label_id)
    if not label:
        raise HTTPException(status_code=404, detail="Label not found")
    
    if label.label_type == "system" and request.name:
        raise HTTPException(status_code=403, detail="Cannot modify system labels")
    
    if request.name:
        _require_free_name(db, request.name, label.id)
    updated = crud_labels.update_label(db, label, request.name, request.color)
    return LabelResponse(
        id=str(updated.id),
        name=updated.name,
        label_type=updated.label_type,
        color=updated.color,
        article_count=0,
    )


@router.delete("/{label_id}")
def delete_label(
    label_id: str,
    db: Session = Depends(get_db),
):
    """Delete one label, also one that came with a starter set. Chief only."""
    if not crud_labels.delete_labels(db, [label_id]):
        raise HTTPException(status_code=404, detail="Label not found")
    return {"message": "Label deleted"}


@router.post("/bulk-delete", response_model=LabelBulkDeleteResponse)
def bulk_delete_labels(
    request: LabelBulkDeleteRequest,
    db: Session = Depends(get_db),
):
    """Delete several labels at once. Chief only. A label that somebody else
    deleted meanwhile is counted, not an error."""
    ids = list(set(request.label_ids))
    deleted = crud_labels.delete_labels(db, ids)
    return LabelBulkDeleteResponse(deleted=deleted, missing=len(ids) - deleted)


@router.get("/suggestions", response_model=list[LabelSuggestion])
def suggest_labels(
    q: str = Query(max_length=200),
    db: Session = Depends(get_db),
):
    # FastAPI skips annotated validators on required Query params.
    phi_guard.require_clean(q, phi_guard.IDENTIFIERS)
    return crud_labels.suggest_labels(db, q)
