"""Schema drift test: the Alembic history must give exactly the models' schema.

Runs `upgrade head` against a fresh temporary SQLite database, then compares
the migrated schema against ``Base.metadata`` via Alembic autogenerate. An
empty diff means models and migrations never drift apart.
"""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from database import Base
from helpers import migrate
from models import LEGACY_TABLES


def test_migrations_match_models(tmp_path):
    url = f"sqlite:///{tmp_path / 'drift.db'}"
    migrate(url, "head")
    engine = create_engine(url)
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={
            "include_name": lambda name, type_, parents: not (
                type_ == "table" and name in LEGACY_TABLES)})
        diff = compare_metadata(context, Base.metadata)
        tables = set(inspect(connection).get_table_names())
    engine.dispose()

    assert diff == [], f"models/migration drift detected:\n{diff}"
    # The only tables without a model, by name: kept as a fallback, unused.
    assert tables - set(Base.metadata.tables) == {"presentations", "events", "alembic_version"}
    assert LEGACY_TABLES == {"presentations", "events"}
