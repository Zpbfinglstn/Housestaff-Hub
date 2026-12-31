"""Announcements and resources persistence (spec: phase 5b).

Thin row operations; every write audits via ``services.audit.record_change``
after it commits, like the other crud modules.
"""

from datetime import date

from sqlalchemy.orm import Session

from models import (
    Announcement,
    CallShift,
    DocumentFile,
    Fellow,
    Project,
    Resource,
    ShiftType,
    SwapRequest,
    TimeOff,
)
from services.audit import _serialize, record_change

# Columns the router may apply on update.
_UPDATABLE_ANNOUNCEMENT_FIELDS = frozenset({"title", "body", "pinned", "expires_on"})
_UPDATABLE_RESOURCE_FIELDS = frozenset({"title", "url", "category"})


# ── Announcements ─────────────────────────────────────
def list_announcements(db: Session, active_only: bool = False, today=None) -> list[Announcement]:
    """Ordered pinned-first, then newest; ``active_only`` drops expired rows."""
    query = db.query(Announcement)
    if active_only and today is not None:
        query = query.filter(
            (Announcement.expires_on.is_(None)) | (Announcement.expires_on >= today)
        )
    return query.order_by(Announcement.pinned.desc(), Announcement.created_at.desc()).all()


def get_announcement(db: Session, announcement_id: str) -> Announcement | None:
    return db.query(Announcement).filter(Announcement.id == announcement_id).first()


def create_announcement(db: Session, **fields) -> Announcement:
    row = Announcement(**fields)
    db.add(row)
    db.commit()
    db.refresh(row)
    record_change(db, "announcement", "create", after=row)
    return row


def update_announcement(db: Session, row: Announcement, **changes) -> Announcement:
    before = _serialize(row)
    for field, value in changes.items():
        if field in _UPDATABLE_ANNOUNCEMENT_FIELDS:
            setattr(row, field, value)
    db.commit()
    db.refresh(row)
    record_change(db, "announcement", "update", entity_id=row.id, before=before, after=row)
    return row


def delete_announcement(db: Session, row: Announcement) -> None:
    before = _serialize(row)
    db.delete(row)
    db.commit()
    record_change(db, "announcement", "delete", entity_id=row.id, before=before)


# ── Resources ─────────────────────────────────────────
def list_resources(db: Session) -> list[Resource]:
    # SQLite orders NULLs first, so uncategorised resources lead.
    return db.query(Resource).order_by(Resource.category, Resource.title).all()


def get_resource(db: Session, resource_id: str) -> Resource | None:
    return db.query(Resource).filter(Resource.id == resource_id).first()


def create_resource(db: Session, **fields) -> Resource:
    row = Resource(**fields)
    db.add(row)
    db.commit()
    db.refresh(row)
    record_change(db, "resource", "create", after=row)
    return row


def update_resource(db: Session, row: Resource, **changes) -> Resource:
    before = _serialize(row)
    for field, value in changes.items():
        if field in _UPDATABLE_RESOURCE_FIELDS:
            setattr(row, field, value)
    db.commit()
    db.refresh(row)
    record_change(db, "resource", "update", entity_id=row.id, before=before, after=row)
    return row


def delete_resource(db: Session, row: Resource) -> None:
    before = _serialize(row)
    db.delete(row)
    db.commit()
    record_change(db, "resource", "delete", entity_id=row.id, before=before)


# ── Dashboard queries (read-only aggregation) ─────────
def held_documents(db: Session) -> int:
    """Uploads that wait for the chief's decision. For a chief's eyes only."""
    return db.query(DocumentFile).filter(DocumentFile.status == "held").count()


def pending_counts(db: Session) -> tuple[int, int]:
    """``(pending time-off, pending swaps)`` for the dashboard counters."""
    time_off = db.query(TimeOff).filter(TimeOff.status == "pending").count()
    swaps = db.query(SwapRequest).filter(SwapRequest.status == "pending").count()
    return time_off, swaps


def project_targets(db: Session, start: date, end: date) -> list[Project]:
    """Projects whose target date falls within ``[start, end]``, soonest first.

    Completed projects are left out: a finished project's target date is no
    longer something to plan around.
    """
    return (
        db.query(Project)
        .filter(
            Project.target_date >= start,
            Project.target_date <= end,
            Project.stage != "complete",
        )
        .order_by(Project.target_date, Project.title)
        .all()
    )


def next_shifts_for_fellow(db: Session, fellow_id: str, start: date, limit: int = 5):
    """``(CallShift, ShiftType, Fellow)`` tuples for one fellow, soonest first."""
    return (
        db.query(CallShift, ShiftType, Fellow)
        .join(ShiftType, CallShift.shift_type_id == ShiftType.id)
        .join(Fellow, CallShift.fellow_id == Fellow.id)
        .filter(CallShift.fellow_id == fellow_id, CallShift.date >= start)
        .order_by(CallShift.date, ShiftType.key)
        .limit(limit)
        .all()
    )