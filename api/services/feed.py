"""Calendar-feed tokens and feed content (spec: phase 5, the .ics feed).

The chief creates a token with ``POST /api/feed/token``; the plaintext is
returned once and only its SHA-256 is stored. The public
``GET /api/feed/{token}.ics`` compares in constant time and 404s on any
bad token. The feed itself carries only dates/times, shift type names,
fellow names, event titles and locations — never notes or free text.
"""

import hashlib
import hmac
import secrets

from sqlalchemy.orm import Session

from models import FeedToken
from services.throttle import SlidingWindow


def new_token() -> str:
    """A 256-bit random token, URL-safe (43 characters)."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def store_token(db: Session, token: str) -> FeedToken:
    """Replace whatever token exists (regenerating revokes the old one)."""
    row = db.query(FeedToken).first()
    if row is not None:
        db.delete(row)
        db.flush()
    row = FeedToken(token_hash=hash_token(token))
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def current_token(db: Session) -> FeedToken | None:
    return db.query(FeedToken).first()


def revoke_token(db: Session) -> bool:
    """Delete the stored token; False when none existed."""
    row = db.query(FeedToken).first()
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True


def token_matches(db: Session, presented: str) -> bool:
    """Constant-time check of a presented token against the stored hash."""
    row = current_token(db)
    if row is None or not presented:
        return False
    return hmac.compare_digest(row.token_hash, hash_token(presented))


def _summary(session) -> str:
    """"Journal Club: A trial of X — Ada", without saying anything twice."""
    from crud import conferences as crud_conferences

    title, names = crud_conferences.display_title(session), crud_conferences.presenter_names(session)
    series = session.series.name if session.series else ""
    if series.casefold() not in title.casefold():
        title = f"{series}: {title}"
    return f"{title} — {names}" if names else title


def feed_items(db: Session, today) -> list[dict]:
    """The calendar entries: upcoming call shifts, conference sessions, and —
    while the chief has backup on — backup weeks. Oldest first.

    Shifts become all-day entries ("Weekend call — Ada"); sessions keep their
    start time when they have one. Cancelled ones are left out. UIDs are derived
    from row ids, so they are stable across regenerations of the same data.
    """
    from crud import backup as crud_backup
    from crud import call as crud_call
    from crud import conferences as crud_conferences
    from crud import settings as crud_settings

    items = []
    for shift, type_row, fellow in crud_call.list_shift_rows(db, today, None):
        items.append(
            {
                "uid": f"call-{shift.id}@housestaff-hub",
                "day": shift.date,
                "start_time": None,
                "summary": f"{type_row.name} — {fellow.name}",
            }
        )
    for session in crud_conferences.list_sessions(db, today):
        items.append(
            {
                # "event" since the first version: subscribers know these ids.
                "uid": f"event-{session.id}@housestaff-hub",
                "day": session.date,
                "start_time": session.start_time,
                "summary": _summary(session),
                "location": session.location,
            }
        )
    if crud_settings.get_value(db, "backup_enabled"):
        for row in crud_backup.list_weeks(db, start=today):
            items.append(
                {
                    "uid": f"backup-{row.id}@housestaff-hub",
                    "day": row.week_start,
                    "start_time": None,
                    "summary": f"Backup — {row.fellow.name}",
                }
            )
    items.sort(key=lambda item: (item["day"], item["uid"]))
    return items


# ── Rate limiting (spec: the public GET is limited, in process, per client IP) ──
class FeedRateLimiter(SlidingWindow):
    """60 requests per minute by default."""

    def __init__(self, limit: int = 60, window: float = 60.0) -> None:
        super().__init__(limit, window)


feed_limiter = FeedRateLimiter()
