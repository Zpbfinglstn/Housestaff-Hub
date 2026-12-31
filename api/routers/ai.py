"""AI Assist: the chief's provider settings, and summaries of articles.

``settings_router`` is under /api/settings, which the access policy keeps for the
chief. The key goes in here and never comes out again.
"""

import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from crud import articles as crud_articles
from database import get_db
from models import Article
from schemas import AiSettingsRequest, SettingsTestResponse, SummaryRequest
from services import ai_client, ai_config, ai_summaries, auth_service
from services.ai_client import AiError
from services.caller import CHIEF, request_caller

settings_router = APIRouter()
summaries_router = APIRouter()

# A check waits for the provider, so one at a time is enough.
_checking = threading.Lock()
_LONGEST_CHECK = 50  # many reverse proxies give up after 60


def _incomplete(error: ai_config.NotReady) -> HTTPException:
    """The shape of a validation error, so the message appears at the field."""
    return HTTPException(status_code=422, detail=[
        {"loc": ["body", error.field], "msg": str(error), "type": "value_error"}])


def _candidate(body: AiSettingsRequest) -> ai_client.AiConfig:
    try:
        return ai_config.candidate(body)
    except ai_config.NotReady as error:
        raise _incomplete(error)


# ── Settings (chief) ──────────────────────────────────
@settings_router.get("/ai")
def get_ai_settings(db: Session = Depends(get_db)) -> dict:
    return ai_config.view(db)


@settings_router.put("/ai")
def save_ai_settings(body: AiSettingsRequest, db: Session = Depends(get_db)) -> dict:
    try:
        ai_config.save(db, body)
    except ai_config.NotReady as error:
        raise _incomplete(error)
    return ai_config.view(db)


@settings_router.delete("/ai")
def remove_ai_settings(db: Session = Depends(get_db)) -> dict:
    """Forget the provider and its key."""
    ai_config.remove(db)
    return ai_config.view(db)


@settings_router.post("/ai/models")
def list_ai_models(body: AiSettingsRequest) -> dict:
    """What the provider in the form offers. Nothing is saved."""
    config = _candidate(body)
    if not _checking.acquire(timeout=5):
        raise HTTPException(status_code=503, detail="Another check is running. Try again shortly")
    try:
        return {"models": ai_client.list_models(config)}
    except AiError as error:
        # Not a 502: some reverse proxies replace those with a page of their own.
        raise HTTPException(status_code=422, detail=str(error))
    finally:
        _checking.release()


@settings_router.post("/ai/test", response_model=SettingsTestResponse)
def test_ai_settings(body: AiSettingsRequest) -> SettingsTestResponse:
    """Ask the provider in the form one tiny question. Nothing is saved."""
    config = _candidate(body)
    if not config.model:
        raise _incomplete(ai_config.NotReady("model", "Choose a model first"))
    if not _checking.acquire(timeout=5):
        raise HTTPException(status_code=503, detail="Another check is running. Try again shortly")
    started = time.monotonic()
    try:
        ai_client.complete(config, "You answer very briefly.", "Reply with the word: ready",
                           timeout=min(config.timeout_seconds, _LONGEST_CHECK))
    except AiError as error:
        return SettingsTestResponse(success=False, message=str(error))
    finally:
        _checking.release()
    return SettingsTestResponse(
        success=True, message=f"It works. The model answered in {time.monotonic() - started:.1f} seconds")


# ── Summaries ─────────────────────────────────────────
def _article(db: Session, article_id: str) -> Article:
    article = crud_articles.get_article(db, article_id)
    if not article:
        raise HTTPException(status_code=404, detail="Article not found")
    return article


@summaries_router.get("/{article_id}/summaries")
def get_summaries(article_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    is_chief = request_caller(request).role == CHIEF
    return ai_summaries.overview(db, _article(db, article_id), is_chief)


@summaries_router.post("/{article_id}/summaries", status_code=202)
def write_summary(article_id: str, body: SummaryRequest, request: Request,
                  db: Session = Depends(get_db)) -> dict:
    """Start writing (or rewriting) one. The page asks for the result."""
    caller = request_caller(request)
    article, is_chief = _article(db, article_id), caller.role == CHIEF
    client = caller.account_id or auth_service.client_key(
        request.client.host if request.client else None)
    try:
        ai_summaries.start(db, article, body.kind, is_chief=is_chief, client=client)
    except ai_summaries.Refused as error:
        raise HTTPException(status_code=error.status, detail=str(error))
    return ai_summaries.overview(db, article, is_chief)


@summaries_router.delete("/{article_id}/summaries/{kind}")
def delete_summary(article_id: str, kind: str, db: Session = Depends(get_db)) -> dict[str, str]:
    """(chief)"""
    if not ai_summaries.delete(db, _article(db, article_id), kind):
        raise HTTPException(status_code=404, detail="There is no such summary")
    return {"message": "Summary deleted"}
