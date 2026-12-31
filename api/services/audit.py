"""Append-only audit log helpers.

Call :func:`record_change` from the existing write paths after a change has
been committed. Failures to record a change must never break the user's
request, so all serialization/commit problems are swallowed and logged.

Each entry names the acting role, taken from ``current_actor_role``, and the
person when they signed in with their own login (``current_caller``).
"""

import json
import logging
from contextvars import ContextVar

from sqlalchemy.orm import Session

from models import AuditLog
from services.caller import Caller

logger = logging.getLogger(__name__)

# Set per request by the access policy; "system" outside a request.
current_actor_role: ContextVar[str] = ContextVar("current_actor_role", default="system")
current_caller: ContextVar[Caller] = ContextVar("current_caller", default=Caller())

# Marker left behind when a field's value is erased from the log.
REDACTED = "[redacted]"

# Field names whose values are secrets or hashes of secrets. They are stripped
# when recorded (so a hash never reaches the database) and again when served
# (so an entry written before a field was renamed cannot leak one either).
SECRET_FIELDS = frozenset({
    "password", "password_hash", "token", "token_hash", "secret", "secret_key",
    "api_key", "apikey", "session", "session_token", "access_token",
    "refresh_token", "private_key", "invite_hash", "invite_code",
})


def strip_secrets(data):
    """Recursively replace values of secret-named fields with ``REDACTED``.

    Keys are matched exactly; nested dicts and lists are walked. Anything
    that is not a dict or list passes through unchanged.
    """
    if isinstance(data, dict):
        return {
            key: (REDACTED if key in SECRET_FIELDS else strip_secrets(value))
            for key, value in data.items()
        }
    if isinstance(data, list):
        return [strip_secrets(item) for item in data]
    return data

# ``created_at`` / ``updated_at`` / ``swapped_at`` / ``uploaded_at`` columns are
# timestamped server-side noise on every update; drop them so ``before`` /
# ``after`` only show fields a human actually changed.
_SKIP_COLUMNS = {"created_at", "updated_at", "swapped_at", "uploaded_at", "version"}


def _serialize(obj) -> dict | None:
    """Serialize an ORM object to a JSON-able dict of its column values."""
    if obj is None:
        return None
    table = type(obj).__table__
    data = {}
    for col in table.columns:
        name = col.name
        if name in _SKIP_COLUMNS:
            continue
        value = getattr(obj, name, None)
        if hasattr(value, "isoformat"):
            value = value.isoformat()
        data[name] = value
    return data


def _to_jsonable(obj):
    """Coerce ORM objects / lists of them into plain JSON-able structures."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj
    if isinstance(obj, (list, tuple)):
        return [_to_jsonable(item) for item in obj]
    if hasattr(obj, "__table__"):
        return _serialize(obj)
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    return obj


def _extract_id(obj):
    """Best-effort entity id from a JSON-able structure (dict or list of dicts)."""
    if isinstance(obj, dict) and obj.get("id"):
        return str(obj["id"])
    if isinstance(obj, (list, tuple)) and obj:
        return _extract_id(obj[0])
    return None


def record_change(
    db: Session,
    entity: str,
    action: str,
    *,
    entity_id: str | None = None,
    before=None,
    after=None,
    actor_role: str | None = None,
    actor: Caller | None = None,
) -> None:
    """Record a change in the audit log.

    ``before`` / ``after`` may be ORM objects (serialized via their column
    values), lists of ORM objects, plain dicts, or ``None``. The row is
    committed independently so a later failure in the caller's transaction
    cannot roll back the log entry. ``actor`` is only needed where the request
    itself signs somebody in.
    """
    record_changes(db, entity, action, [(entity_id, before, after)],
                   actor_role=actor_role, actor=actor)


def record_changes(
    db: Session,
    entity: str,
    action: str,
    changes: list[tuple],
    *,
    actor_role: str | None = None,
    actor: Caller | None = None,
) -> None:
    """One entry per ``(entity_id | None, before, after)``, in a single commit."""
    actor_role = actor_role or (actor.role if actor else current_actor_role.get())
    actor = actor or current_caller.get()
    entity_id = None
    try:
        for entity_id, before, after in changes:
            before_jsonable = strip_secrets(_to_jsonable(before))
            after_jsonable = strip_secrets(_to_jsonable(after))
            if entity_id is None:
                for candidate in (after_jsonable, before_jsonable):
                    entity_id = _extract_id(candidate)
                    if entity_id:
                        break
            db.add(AuditLog(
                entity=entity,
                entity_id=entity_id,
                action=action,
                actor_role=actor_role,
                actor_id=actor.person_id,
                actor_name=actor.name,
                before=json.dumps(before_jsonable, default=str, ensure_ascii=False)
                if before_jsonable is not None
                else None,
                after=json.dumps(after_jsonable, default=str, ensure_ascii=False)
                if after_jsonable is not None
                else None,
            ))
        db.commit()
    except Exception:
        # Never let audit logging take the request down with it.
        logger.exception("audit: failed to record %s %s %s", entity, action, entity_id)
        db.rollback()


def redact_field(db: Session, entity_id: str, field: str) -> int:
    """Replace ``field``'s value with ``REDACTED`` in every entry for ``entity_id``.

    Used when an article is deleted: its abstract must not linger in the log.
    Entries whose JSON cannot be parsed are left untouched. Returns the number
    of entries changed.
    """
    rows = db.query(AuditLog).filter(AuditLog.entity_id == str(entity_id)).all()
    changed = 0
    for row in rows:
        for column in ("before", "after"):
            raw = getattr(row, column)
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(data, dict) and field in data:
                data[field] = REDACTED
                setattr(row, column, json.dumps(data, default=str, ensure_ascii=False))
                changed += 1
    if changed:
        db.commit()
    return changed