"""Test harness.

The suite runs against the app's own engine on a throwaway DATA_DIR, so tests
exercise the real migrations, the real session layer and the real access
policy; nothing under api/data is touched.
"""

import atexit
import os
import re
import shutil
import sys
import tempfile

# Ensure api/ and tests/ are importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from helpers import BASE_URL, CHIEF_PASSWORD, CSRF, FELLOW_PASSWORD  # noqa: E402

_DATA_DIR = tempfile.mkdtemp(prefix="housestaff-hub-tests-")
atexit.register(shutil.rmtree, _DATA_DIR, ignore_errors=True)

os.environ.update(
    DATA_DIR=_DATA_DIR,
    CHIEF_PASSWORD=CHIEF_PASSWORD,
    FELLOW_PASSWORD=FELLOW_PASSWORD,
    # Tests must never download or load an embedding model: semantic search is
    # off here; individual tests inject a fake embedder instead.
    SEMANTIC_SEARCH="false",
)
for _name in ("DATABASE_URL", "UPLOAD_DIR", "STATIC_DIR", "SECRET_KEY", "APP_ENV",
              "COOKIE_SECURE", "MAX_UPLOAD_MB", "OPENROUTER_API_KEY", "OPENROUTER_BASE_URL",
              "OPENROUTER_MODEL", "TZ"):
    os.environ.pop(_name, None)

import pytest  # noqa: E402
from argon2 import PasswordHasher  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import event  # noqa: E402

import database  # noqa: E402
from database import Base, SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import LEGACY_TABLES  # noqa: E402
from services import access_policy, ai_config, ai_summaries, auth_service, people  # noqa: E402
from services.auto_labeler import AutoLabeler  # noqa: E402
from services.startup import run_startup  # noqa: E402

# Durability is irrelevant for a throwaway DB; skipping fsync keeps tests fast.
event.listen(
    database.engine,
    "connect",
    lambda conn, _record: conn.execute("PRAGMA synchronous=OFF"),
)

_OLD_TABLE = re.compile(rf'(?i)\b(?:from|join|into|update)\s+"?(?:{"|".join(LEGACY_TABLES)})\b')


@event.listens_for(database.engine, "before_cursor_execute")
def _old_tables_are_out_of_use(conn, cursor, statement, parameters, context, executemany):
    """Migrations have their own connection; the app must never touch these."""
    assert not _OLD_TABLE.search(statement), f"the app used an old table: {statement}"


# Cheap hashing for tests only; test_password_storage.py checks the production cost.
PRODUCTION_HASHER = auth_service.HASHER
auth_service.HASHER = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
auth_service.SCRYPT_COST = (16, 8, 1)


@pytest.fixture(scope="session", autouse=True)
def _started_app():
    run_startup()


@pytest.fixture
def production_hasher(monkeypatch):
    monkeypatch.setattr(auth_service, "HASHER", PRODUCTION_HASHER)
    return PRODUCTION_HASHER


@pytest.fixture
def db_session():
    """An empty database holding only the two role credentials."""
    session = SessionLocal()
    for table in reversed(Base.metadata.sorted_tables):
        session.execute(table.delete())
    session.commit()
    auth_service.seed_credentials(session, CHIEF_PASSWORD, FELLOW_PASSWORD)
    people.use_start_month(people.DEFAULT_START_MONTH)
    auth_service.login_limiter.reset()
    access_policy.fellow_writes.reset()
    access_policy.fellow_uploads.reset()
    ai_config.forget_key()
    ai_summaries.reset()
    AutoLabeler.limit.reset()
    AutoLabeler.trainee_limit.reset()
    try:
        yield session
    finally:
        session.close()


def _make_client(role: str | None) -> TestClient:
    client = TestClient(app, base_url=BASE_URL, headers=CSRF)
    if role:
        with SessionLocal() as db:
            token = auth_service.issue_token(db, role)
        # The jar's spelling of host "testserver", so server cookies replace it.
        client.cookies.set(auth_service.SESSION_COOKIE, token, domain="testserver.local")
    return client


@pytest.fixture
def client(db_session):
    """Signed in as chief (full access)."""
    return _make_client("chief")


@pytest.fixture
def fellow_client(db_session):
    return _make_client("fellow")


@pytest.fixture
def anon_client(db_session):
    return _make_client(None)
