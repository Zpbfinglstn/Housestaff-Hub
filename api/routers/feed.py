"""Calendar-feed endpoints (spec: phase 5, prefix /api/feed).

``POST /token`` mints the 256-bit token and returns the plaintext exactly
once (only its SHA-256 is stored); ``GET /status`` reports whether a token
exists; ``DELETE /token`` revokes it. ``GET /{token}.ics`` is the public
RFC 5545 feed: any bad token is a 404, matches are compared in constant
time, and the route is rate limited per client IP. The token never reaches
the audit log or uvicorn's access log (see services/log_redaction.py).
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from database import get_db
from schemas import FeedRevokeResponse, FeedStatusResponse, FeedTokenResponse
from services import clock
from services import feed as feed_service
from services import ics
from services.audit import record_change
from services.auth_service import client_key

router = APIRouter()


@router.post("/token", response_model=FeedTokenResponse)
def create_token(db: Session = Depends(get_db)):
    token = feed_service.new_token()
    feed_service.store_token(db, token)
    # Audit the rotation without the secret: neither the token nor its hash
    # goes into the log (services/audit.py strips secret-named fields too).
    record_change(db, "feed_token", "create")
    return FeedTokenResponse(token=token, feed_url=f"/api/feed/{token}.ics")


@router.get("/status", response_model=FeedStatusResponse)
def token_status(db: Session = Depends(get_db)):
    row = feed_service.current_token(db)
    return FeedStatusResponse(exists=row is not None, created_at=row.created_at if row else None)


@router.delete("/token", response_model=FeedRevokeResponse)
def revoke_token(db: Session = Depends(get_db)):
    if not feed_service.revoke_token(db):
        raise HTTPException(status_code=404, detail="No feed token exists")
    record_change(db, "feed_token", "delete")
    return FeedRevokeResponse(message="Feed token revoked")


@router.get("/{token}.ics")
def calendar_feed(token: str, request: Request, db: Session = Depends(get_db)):
    client = client_key(request.client.host if request.client else None)
    if not feed_service.feed_limiter.allow(client):
        raise HTTPException(status_code=429, detail="Too many feed requests")
    if not feed_service.token_matches(db, token):
        # Same answer for "no token", "wrong token" and "revoked token".
        raise HTTPException(status_code=404, detail="Feed not found")
    body = ics.build_ics(feed_service.feed_items(db, clock.today()))
    return Response(content=body, media_type="text/calendar; charset=utf-8")