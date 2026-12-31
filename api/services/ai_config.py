"""Which AI provider is in use, and where its key is kept.

Settings a chief saves are one row in ``ai_settings``. The key is not in the
database: it is in ``DATA_DIR/ai_key.json``, readable by the app only, and
backups (database and PDFs) do not hold it. The file also names the provider and
the address the key was entered for. A key is handed out for exactly that
address and no other, so neither a changed setting nor a restored database can
send it somewhere else.

An install that sets ``OPENROUTER_API_KEY`` in the environment keeps working as
long as no row was saved.
"""

import json
import logging
import os
import re
import tempfile
import threading
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy.orm import Session

from config import settings
from models import AiSettings
from services import ai_client, storage
from services.ai_client import AiConfig
from services.ai_providers import DEFAULT, PROVIDERS, catalogue

logger = logging.getLogger(__name__)

_lock = threading.RLock()

# Copied between the stored row, the configuration and the settings page.
OPTIONS = ("timeout_seconds", "max_output_tokens", "temperature", "max_article_chars",
           "extra_instructions")


class NotReady(ValueError):
    """Something is missing. ``field`` says where on the form."""

    def __init__(self, field: str, message: str) -> None:
        self.field = field
        super().__init__(message)


# ── Addresses ─────────────────────────────────────────
def clean_base_url(text: str) -> str:
    """The address as it is stored and compared. Raises ``ValueError``."""
    parts = urlsplit(text.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Enter an address that begins with http:// or https://")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise ValueError("Enter the plain address, without a name, password or “?” in it")
    try:
        port = parts.port
        host = parts.hostname.encode("ascii").decode()
    except ValueError:
        raise ValueError("This address is not valid") from None
    path = re.sub(r"/+(chat/completions|messages|models)$", "", parts.path.rstrip("/")).rstrip("/")
    if not re.fullmatch(r"[\w.:-]+", host) or not re.fullmatch(r"(?:/[\w.~-]+)*", path, re.ASCII):
        raise ValueError("This address is not valid")
    if {".", ".."} & set(path.split("/")):
        raise ValueError("This address is not valid")
    host = f"[{host}]" if ":" in host else host
    # Every server listed in ai_providers.py has its interface under /v1.
    return urlunsplit((parts.scheme, f"{host}:{port}" if port else host, path or "/v1", "", ""))


# ── The key file ──────────────────────────────────────
def _key_path() -> str:
    return str(storage.data_dir() / "ai_key.json")


def _saved() -> dict:
    try:
        with open(_key_path(), encoding="utf-8") as handle:
            saved = json.load(handle)
        return saved if isinstance(saved, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.warning("The saved AI key cannot be read. Enter it again in Settings")
        return {}


def _save_key(provider: str, base_url: str, api_key: str) -> None:
    # mkstemp makes the file private from the start; the rename is atomic.
    fd, temporary = tempfile.mkstemp(dir=storage.data_dir(), prefix=".ai_key-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"provider": provider, "base_url": base_url, "api_key": api_key}, handle)
        os.replace(temporary, _key_path())
    except BaseException:
        os.unlink(temporary)
        raise


def forget_key() -> None:
    try:
        os.unlink(_key_path())
    except FileNotFoundError:
        pass


def key_for(provider: str, base_url: str) -> str:
    """The key entered for this provider at this very address, else nothing."""
    saved = _saved()
    if saved.get("provider") == provider and saved.get("base_url") == base_url:
        return str(saved.get("api_key") or "")
    env = environment()
    if env and env.provider == provider and env.base_url == base_url:
        return env.api_key
    return ""


# ── Which configuration applies ───────────────────────
def environment() -> AiConfig | None:
    """The configuration from ``OPENROUTER_...`` variables, as in earlier versions."""
    if not settings.OPENROUTER_API_KEY:
        return None
    try:
        base_url = clean_base_url(settings.OPENROUTER_BASE_URL)
    except ValueError:
        logger.warning("OPENROUTER_BASE_URL is not a usable address; AI Assist stays off")
        return None
    return AiConfig(
        provider=DEFAULT if base_url == PROVIDERS[DEFAULT].base_url else "custom",
        base_url=base_url,
        model=settings.OPENROUTER_MODEL,
        api_key=settings.OPENROUTER_API_KEY.strip(),
        timeout_seconds=settings.OPENROUTER_TIMEOUT,
        max_output_tokens=settings.OPENROUTER_MAX_TOKENS,
        temperature=settings.OPENROUTER_TEMPERATURE,
        min_interval=settings.OPENROUTER_MIN_INTERVAL,
    )


def _row(db: Session) -> AiSettings | None:
    return db.get(AiSettings, 1)


def _from_row(row: AiSettings) -> AiConfig | None:
    if row.provider not in PROVIDERS:
        return None
    return AiConfig(provider=row.provider, base_url=row.base_url, model=row.model,
                    api_key=key_for(row.provider, row.base_url),
                    **{name: getattr(row, name) for name in OPTIONS})


def _missing(config: AiConfig) -> NotReady | None:
    if PROVIDERS[config.provider].needs_key and not config.api_key:
        return NotReady("api_key", "Enter the API key for this provider")
    if not config.model:
        return NotReady("model", "Choose a model")
    return None


def active(db: Session) -> AiConfig | None:
    """What to use right now, or ``None`` while AI Assist is off or incomplete."""
    if not ai_client.outbound_allowed():
        return None
    row = _row(db)
    if row is None:
        return environment()
    config = _from_row(row) if row.enabled else None
    return config if config and _missing(config) is None else None


def candidate(body) -> AiConfig:
    """The configuration in a form that is not saved yet, to test or to save it.

    A key left out means the saved one, which only exists for its own address.
    """
    provider = PROVIDERS[body.provider]
    if provider.own_address:
        try:
            base_url = clean_base_url(body.base_url or "")
        except ValueError as error:
            raise NotReady("base_url", str(error)) from None
    else:
        base_url = provider.base_url
    return AiConfig(
        provider=provider.id,
        base_url=base_url,
        model=body.model or "",
        api_key=body.api_key or key_for(provider.id, base_url),
        **{name: getattr(body, name) for name in OPTIONS},
    )


# ── Saving ────────────────────────────────────────────
def _audited(row: AiSettings, key_saved: bool) -> dict:
    provider = PROVIDERS.get(row.provider)
    return {"enabled": row.enabled, "provider": provider.label if provider else row.provider,
            "base_url": row.base_url,
            "model": row.model, **{name: getattr(row, name) for name in OPTIONS},
            "key_saved": key_saved}


def save(db: Session, body) -> None:
    from services.audit import record_change

    with _lock:
        config = candidate(body)
        if body.enabled and (missing := _missing(config)):
            raise missing
        row = _row(db)
        before = row and _audited(row, bool(key_for(row.provider, row.base_url)))
        saved = _saved()
        if body.api_key:
            _save_key(config.provider, config.base_url, body.api_key)
        elif (saved.get("provider"), saved.get("base_url")) != (config.provider, config.base_url):
            forget_key()  # it belongs to an address that is no longer in use
        if row is None:
            row = AiSettings(id=1)
            db.add(row)
        row.enabled = body.enabled
        row.provider, row.base_url, row.model = config.provider, config.base_url, config.model
        for name in OPTIONS:
            setattr(row, name, getattr(config, name))
        db.commit()
        after = _audited(row, bool(config.api_key))
        if body.api_key:
            after["key_replaced"] = True
        record_change(db, "ai_assist", "update" if before else "create", before=before, after=after)


def remove(db: Session) -> None:
    """Forget the setup and the key. An environment key, if any, applies again."""
    from services.audit import record_change

    with _lock:
        row, had_key = _row(db), bool(_saved())
        forget_key()
        if row is not None:
            before = _audited(row, had_key)
            db.delete(row)
            db.commit()
            record_change(db, "ai_assist", "delete", before=before)


# ── For the screens ───────────────────────────────────
def view(db: Session) -> dict:
    """The settings page's data. Says whether a key is saved, never what it is."""
    row = _row(db)
    env = environment()
    config = (_from_row(row) if row else env) or AiConfig(
        provider=DEFAULT, base_url=PROVIDERS[DEFAULT].base_url,
        model=PROVIDERS[DEFAULT].default_model)
    return {
        "on": active(db) is not None,
        "allowed": ai_client.outbound_allowed(),
        "source": "app" if row else "environment" if env else "none",
        "environment_key": env is not None,
        "key_saved": bool(config.api_key),
        "provider": config.provider,
        "base_url": config.base_url,
        "model": config.model,
        **{name: getattr(config, name) for name in OPTIONS},
        "providers": catalogue(),
    }


def label_of(config: AiConfig) -> str:
    """Who receives the text, for people: a name, or the server's address."""
    provider = PROVIDERS[config.provider]
    if not provider.own_address:
        return provider.label
    host = urlsplit(config.base_url).hostname
    return f"{provider.label} at {host}" if provider.local else host
