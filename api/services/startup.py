"""One-time work before the first request: schema, secrets, seed rows."""

from config import settings
from database import SessionLocal, run_migrations
from services import auth_service


def run_startup() -> None:
    """Prepare the database. Raises ``StartupError`` on unsafe configuration."""
    from crud import call as crud_call
    from crud import labels as crud_labels
    from crud import settings as crud_settings
    from services import conference_upkeep, people

    run_migrations()
    auth_service.get_secret_key()
    with SessionLocal() as db:
        auth_service.seed_credentials(db, settings.CHIEF_PASSWORD, settings.FELLOW_PASSWORD)
        # No default fellows are seeded.
        # Labels are not seeded here either: the chief picks a starter set on
        # the setup page or applies one from the Library. Applying a set only
        # adds missing labels, so existing installs keep their labels and a
        # "none" choice stays none across restarts.
        crud_settings.seed_default_settings(db)
        crud_call.seed_shift_types(db)
        # A zone chosen in the app wins over the TZ environment variable.
        settings.TZ = crud_settings.stored_time_zone(db) or settings.TZ
        people.use_start_month(crud_settings.get_value(db, "academic_year_start_month"))
    conference_upkeep.top_up()
    conference_upkeep.purge_documents()
