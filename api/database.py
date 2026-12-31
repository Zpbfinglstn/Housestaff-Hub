import os
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from config import settings
from services import storage

if settings.DATABASE_URL.startswith("sqlite"):
    storage.make_dirs()  # before the database file is opened


def make_engine(url: str, throwaway: bool = False) -> Engine:
    """``throwaway``: nobody minds if a power cut damages it, so writes are fast."""
    sqlite = url.startswith("sqlite")
    made = create_engine(
        url,
        connect_args={"check_same_thread": False} if sqlite else {},
        pool_pre_ping=not sqlite,
        # Keep submitted text and password hashes out of logged SQL errors.
        hide_parameters=True,
    )
    if sqlite:

        @event.listens_for(made, "connect")
        def _set_sqlite_pragmas(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            if throwaway:
                cursor.execute("PRAGMA synchronous=OFF")
            cursor.close()

    return made


engine = make_engine(settings.DATABASE_URL)
# The databases of the open demos, by id. Filled by services/demo.py only.
demo_engines: dict[str, Engine] = {}


class _DataSession(Session):
    """Bound for life when it is opened: to the demo of the request, else to the
    real database. A demo that is gone raises; it never falls back."""

    def __init__(self, bind=None, **options):
        demo = storage.demo_id()
        super().__init__(bind=demo_engines[demo] if demo else bind, **options)


SessionLocal = sessionmaker(class_=_DataSession, autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def run_migrations() -> None:
    """Apply all Alembic migrations (single baseline on a fresh DB).

    The Alembic history is the only schema source; ``Base.metadata.create_all``
    is never used at runtime.
    """
    import models  # noqa: F401 - needed to register models with Base

    from alembic import command
    from alembic.config import Config

    api_dir = os.path.dirname(os.path.abspath(__file__))
    alembic_cfg = Config(os.path.join(api_dir, "alembic.ini"))
    alembic_cfg.set_main_option("script_location", os.path.join(api_dir, "alembic"))
    # Percent-encode so URLs with special chars survive Config interpolation.
    alembic_cfg.set_main_option(
        "sqlalchemy.url", settings.DATABASE_URL.replace("%", "%%")
    )
    command.upgrade(alembic_cfg, "head")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
