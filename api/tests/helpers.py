"""Shared constants and small builders for the test suite."""

import hashlib
import re

CHIEF_PASSWORD = "granite-otter-lantern-42"
FELLOW_PASSWORD = "violet-harbor-compass-17"
CSRF = {"X-Requested-With": "housestaff-hub"}

# https so the client sends the Secure session cookie back.
BASE_URL = "https://testserver"


def old_hash(password: str) -> str:
    """As the first version stored a password, before Argon2id."""
    salt = b"0123456789abcdef"
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16, r=8, p=1, dklen=32)
    return f"scrypt$16$8$1${salt.hex()}${digest.hex()}"


def concrete_path(template: str) -> str:
    """Turn a route template into a requestable path (``{id}`` -> ``x``)."""
    return re.sub(r"\{[^}]+\}", "x", template)


def all_routes(app) -> list[tuple[str, str]]:
    """Every (method, template) the app serves, including included routers.

    ``app.routes`` alone is not enough: current FastAPI keeps included routers
    as opaque entries there, so a naive walk would silently check nothing.
    """
    from fastapi.routing import iter_route_contexts

    found = []
    for context in iter_route_contexts(app.routes):
        for method in sorted(context.methods or {"GET"}):
            found.append((method, context.path))
    return found


def migrate(url: str, revision: str) -> None:
    """Bring the database at ``url`` to an Alembic revision, as startup does."""
    import os
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    api_dir = Path(__file__).resolve().parents[1]
    config = Config(str(api_dir / "alembic.ini"))
    config.set_main_option("script_location", str(api_dir / "alembic"))
    os.environ["DATABASE_URL"] = url
    try:
        command.upgrade(config, revision)
    finally:
        os.environ.pop("DATABASE_URL", None)


def add_presentation(db, name, day, article_id=None):
    """A journal-club session with one presenter, as ``POST /api/schedule`` makes it."""
    from crud import presentations

    return presentations.create_presentation(db, article_id, name, day)


def make_pdf(text: str = "A trial of early endoscopy in patients with GI bleeding") -> bytes:
    from services import text_pdf

    return text_pdf.write(text)
