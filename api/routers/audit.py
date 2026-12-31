"""Read-only query endpoint for the audit log (the chief's Change log page).

Filtering: ``entity`` (e.g. ``article``), ``action`` (``create`` / ``update``
/ ``delete`` / ``replace``), ``entity_id``, and ``since`` / ``until`` (ISO
timestamps, inclusive). ``before`` / ``after`` come back as parsed JSON
objects (or ``null``), with secret-named fields stripped (see services.audit).
"""

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from models import AuditLog
from schemas import MAX_OFFSET, AuditEntry, AuditListResponse
from services.audit import strip_secrets

router = APIRouter()


def _loads(raw: str | None):
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return raw


def _timestamp(value: str | None, name: str):
    """Parse an ISO timestamp filter into a naive UTC datetime.

    Without an offset it is the program's local time, as shown on the page.
    The log stores naive UTC (``datetime.utcnow``); a bound datetime makes
    SQLAlchemy format the comparison the same way, so the window works no
    matter which separator the caller used.
    """
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{name} must be an ISO timestamp")
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=ZoneInfo(settings.TZ))
    try:
        return stamp.astimezone(timezone.utc).replace(tzinfo=None)
    except OverflowError:
        return stamp.replace(tzinfo=None)  # year 1 or 9999


@router.get("", response_model=AuditListResponse)
def list_audit_entries(
    entity: str | None = Query(None),
    action: str | None = Query(None),
    entity_id: str | None = Query(None),
    since: str | None = Query(None, description="ISO timestamp, e.g. 2026-09-01T00:00:00Z"),
    until: str | None = Query(None, description="ISO timestamp, inclusive end of the window"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    db: Session = Depends(get_db),
):
    since_at = _timestamp(since, "since")
    until_at = _timestamp(until, "until")
    query = db.query(AuditLog)
    if entity:
        query = query.filter(AuditLog.entity == entity)
    if action:
        query = query.filter(AuditLog.action == action)
    if entity_id:
        query = query.filter(AuditLog.entity_id == entity_id)
    if since_at:
        query = query.filter(AuditLog.created_at >= since_at)
    if until_at:
        query = query.filter(AuditLog.created_at <= until_at)

    total = query.count()
    rows = (
        query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )

    entries = [
        AuditEntry(
            id=row.id,
            entity=row.entity,
            entity_id=row.entity_id,
            action=row.action,
            actor_role=row.actor_role,
            actor_id=row.actor_id,
            actor_name=row.actor_name,
            before=strip_secrets(_loads(row.before)),
            after=strip_secrets(_loads(row.after)),
            created_at=row.created_at,
        )
        for row in rows
    ]
    return AuditListResponse(total=total, limit=limit, offset=offset, entries=entries)