import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from config import settings
from models import LEGACY_TABLES, Base

config = context.config
if config.config_file_name is not None:
    # Migrations run inside the server process; the default would silence the
    # server's and the app's own loggers from then on.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Single source for the DB URL: the DATABASE_URL env override, else the app
# settings (DATA_DIR-derived SQLite path). run_migrations() and tests that
# need a specific database set DATABASE_URL for the duration of the call.
# Percent-escape so Config interpolation survives special characters.
db_url = os.environ.get("DATABASE_URL") or settings.DATABASE_URL
config.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))

target_metadata = Base.metadata


def include_name(name, type_, parent_names) -> bool:
    """Autogenerate must not propose to drop the tables kept as a fallback."""
    return not (type_ == "table" and name in LEGACY_TABLES)


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, include_name=include_name
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()