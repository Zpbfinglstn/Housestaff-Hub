"""Demo Mode: made-up data in a database and folders of its own.

A chief enters from the sidebar. Their session then names a demo, and the access
policy runs each of its requests inside ``storage.use_demo``. In there
``SessionLocal`` opens the demo's database and every path is below
``DATA_DIR/demo/<id>``, so code that serves a request cannot reach the real data by
accident. Signing in, sessions and the calendar feed never run inside a demo, nor
does anything the app does by itself. A demo that is gone is an error, never a way
back to the real data (``database.demo_engines``).

Every entry makes a new demo. What works on the whole app instead of on the data
(accounts, passwords, AI requests, ...) is refused: see :func:`refusal`.
"""

import logging
import shutil
import threading
import time
import uuid

import database
from database import SessionLocal
from services import storage
from services.audit import current_actor_role, current_caller
from services.caller import CHIEF, Caller

logger = logging.getLogger(__name__)

# The page says which data it is showing ("on" or "off"). When another tab
# entered or left the demo, the request is refused instead of being carried out
# on the other data. The header is only compared: it opens nothing.
HEADER = "X-Demo-Mode"

# These act on the session itself, so they run on the real data.
REAL_ROUTES = frozenset({("POST", "/api/demo/enter"), ("POST", "/api/demo/exit")})
# And with "verify" a page finds out which data it is on.
ANY_PAGE = REAL_ROUTES | {("GET", "/api/auth/verify")}

REFUSED = ("This is switched off in Demo Mode, because it belongs to the real app. "
           "Exit the demo to use it")
# Everything that could reach the real app. In the settings only these may change,
# so a new setting is refused until somebody decides otherwise. The time zone and
# the academic year are kept in memory for the whole app.
_REFUSED_BELOW = ("/api/accounts/", "/api/auth/", "/api/feed/", "/api/settings/")
_OPEN_SETTINGS = frozenset(f"/api/settings/{key}" for key in (
    "program_name", "trainee_word", "final_training_level", "backup_enabled",
    "trainee_document_uploads"))

# Each takes a few MB of disk. The oldest gives way, and its chief is told.
MOST_AT_ONCE = 3
LONGEST = 12 * 3600  # as long as a chief's session
MAX_FILE_MB, MAX_TOTAL_MB = 10, 100

_lock = threading.Lock()
_started: dict[str, float] = {}


def refusal(method: str, path: str) -> str | None:
    """Why this request is not possible in the demo, or None when it is."""
    if path.startswith("/api/settings/backup/"):  # a download, so reading is refused too
        return REFUSED
    if method == "GET" or path in _OPEN_SETTINGS:
        return None
    return REFUSED if f"{path}/".startswith(_REFUSED_BELOW) else None


def exists(demo_id: str) -> bool:
    return demo_id in _started


def create(trainee_word: str) -> str:
    """A fresh demo with sample data; returns its id."""
    with _lock:
        _remove_old(MOST_AT_ONCE - 1)
        demo_id = uuid.uuid4().hex
        # The sample's change log must not carry the name of the real chief.
        role, caller = current_actor_role.set(CHIEF), current_caller.set(Caller(CHIEF))
        try:
            with storage.use_demo(demo_id):
                _fill(demo_id, trainee_word)
        except BaseException:
            _remove(demo_id)
            raise
        finally:
            current_caller.reset(caller)
            current_actor_role.reset(role)
        _started[demo_id] = time.monotonic()
        return demo_id


def _fill(demo_id: str, trainee_word: str) -> None:
    from crud import settings as crud_settings
    from services import call_logic, seed_demo, upload_limits

    storage.make_dirs()
    engine = database.make_engine(f"sqlite:///{storage.data_dir() / 'app.db'}", throwaway=True)
    database.demo_engines[demo_id] = engine
    # Without the migrations: nothing here is ever upgraded, and
    # tests/test_migration_drift.py keeps the two the same.
    database.Base.metadata.create_all(engine)
    with SessionLocal() as db:
        crud_settings.seed_default_settings(db)
        for key, value in (("program_name", "Demo Program"), ("trainee_word", trainee_word),
                           ("academic_year_start_month", str(call_logic.start_month()))):
            crud_settings.set_setting(db, key, value)
        upload_limits.save(db, upload_limits.Limits(MAX_FILE_MB, MAX_TOTAL_MB))
        seed_demo.seed_demo(db)


def close(demo_id: str | None) -> None:
    if demo_id:
        with _lock:
            _remove(demo_id)


def remove_old() -> None:
    """Demos nobody left properly."""
    with _lock:
        _remove_old(MOST_AT_ONCE)


def _remove_old(keep: int) -> None:
    now = time.monotonic()
    newest = sorted(_started, key=_started.get, reverse=True)
    for place, demo_id in enumerate(newest):
        if place >= keep or now - _started[demo_id] > LONGEST:
            _remove(demo_id)
    # Left by an earlier run of the app, or by an upload that outlived its demo.
    folder = storage.demos_dir()
    for path in folder.iterdir() if folder.is_dir() else ():
        if path.name not in _started:
            shutil.rmtree(path, ignore_errors=True)


def _remove(demo_id: str) -> None:
    _started.pop(demo_id, None)
    engine = database.demo_engines.pop(demo_id, None)
    if engine is None:  # not one of ours: never build a path from it
        return
    engine.dispose()
    shutil.rmtree(storage.demos_dir() / demo_id, ignore_errors=True)
