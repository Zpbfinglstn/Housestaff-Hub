"""The settings a chief may edit in the app. Everything else is environment."""

import logging
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from config import settings as app_settings
from models import AppSetting

logger = logging.getLogger(__name__)

EDITABLE_SETTINGS: dict[str, dict[str, str]] = {
    # No stored row means "use the TZ environment variable"; see get_setting.
    "time_zone": {
        "value": "UTC",
        "description": "Decides what day it is for call, announcements and deadlines.",
        "category": "general",
        "value_type": "timezone",
    },
    "program_name": {
        "value": "Housestaff Hub",
        "description": "Name shown in the app",
        "category": "general",
        "value_type": "string",
    },
    "demo_mode_button": {
        "value": "true",
        "description": (
            "A button at the bottom of the sidebar, for chiefs only. It opens a demo with made-up "
            "data that never touches yours."
        ),
        "category": "general",
        "value_type": "boolean",
    },
    "ai_labeling_enabled": {
        "value": "true",
        "description": (
            "Label new articles automatically. Titles, abstracts and label names go to the AI "
            "provider while AI Assist is on; otherwise keywords are used."
        ),
        "category": "ai",
        "value_type": "boolean",
    },
    "ai_trainee_summaries": {
        "value": "true",
        "description": "Trainees may ask for AI summaries. Everybody can read the ones that exist.",
        "category": "ai",
        "value_type": "boolean",
    },
    # The access policy asks this for every upload to Documents by a trainee.
    "trainee_document_uploads": {
        "value": "false",
        "description": "Trainees may upload files to Documents. Everything else there stays with the chief.",
        "category": "documents",
        "value_type": "boolean",
    },
    "backup_enabled": {
        "value": "false",
        "description": (
            "Show the weekly backup person on the dashboard and in the ICS feed. "
            "Backup weeks exist and can be managed while this is off; they are only "
            "surfaced to the app and the feed when it is on."
        ),
        "category": "call",
        "value_type": "boolean",
    },
    # Category "people": shown with the people and login screens, not in the
    # general list. Routers act on changes: sessions end, levels are kept.
    "shared_fellow_login": {
        "value": "true",
        "description": "Trainees may sign in with the one password they all share.",
        "category": "people",
        "value_type": "boolean",
    },
    "academic_year_start_month": {
        "value": "7",
        "description": "The academic year starts on the first of this month (1 to 12): training levels, call equity, auto-fill history, holiday history and conference turns all follow it.",
        "category": "people",
        "value_type": "integer",
    },
    "final_training_level": {
        "value": "",
        "description": "The program's last training level (1 to 10). Empty: nobody is marked as finishing.",
        "category": "people",
        "value_type": "integer",
    },
    "trainee_word": {
        "value": "fellow",
        "description": "What the program calls its trainees: fellows, residents or trainees. Used in messages and labels.",
        "category": "people",
        "value_type": "string",
    },
}
# Lowest and highest value, and whether the setting may be empty.
_NUMBERS = {"academic_year_start_month": (1, 12, False), "final_training_level": (1, 10, True)}
# Settings whose value must be one of a fixed list of words.
_CHOICES = {"trainee_word": ("fellow", "resident", "trainee")}

_MAX_NAME_LENGTH = 80


def seed_default_settings(db: Session) -> None:
    """Insert any missing setting rows with their defaults."""
    present = {row.key for row in db.query(AppSetting)}
    for key, meta in EDITABLE_SETTINGS.items():
        if key not in present and key != "time_zone":
            db.add(AppSetting(key=key, is_secret=False, **meta))
    db.commit()


def get_setting(db: Session, key: str) -> AppSetting:
    """Return the stored row, or an unsaved default when it is missing."""
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if row:
        return row
    defaults = dict(EDITABLE_SETTINGS[key])
    if key == "time_zone":
        defaults["value"] = app_settings.TZ
    return AppSetting(key=key, is_secret=False, **defaults)


def stored_time_zone(db: Session) -> str | None:
    """The zone chosen in the app, or None when there is none that can be used."""
    row = db.query(AppSetting).filter(AppSetting.key == "time_zone").first()
    if row is None or not row.value:
        return None
    try:
        return normalize("time_zone", row.value)
    except ValueError:
        # Every page that needs today's date would fail with it.
        logger.warning("The stored time zone is not usable here. Choose one in Settings.")
        return None


def list_settings(db: Session) -> list[AppSetting]:
    return [get_setting(db, key) for key in EDITABLE_SETTINGS]


def get_value(db: Session, key: str) -> Any:
    """The setting converted to its Python type."""
    row = get_setting(db, key)
    if row.value_type == "integer":
        return int(row.value) if row.value else None
    return row.value == "true" if row.value_type == "boolean" else row.value


def trainee_words(db: Session) -> dict[str, str]:
    """The program's word for its trainees (the ``trainee_word`` setting), in
    the forms user-visible messages need. Plurals are regular: all three words
    take an ``s``."""
    word = get_value(db, "trainee_word")
    if word not in _CHOICES["trainee_word"]:
        word = "fellow"
    many = f"{word}s"
    return {"one": word, "many": many, "One": word.capitalize(), "Many": many.capitalize()}


def normalize(key: str, value: Any) -> str:
    """Validate a submitted value and return its stored form."""
    if EDITABLE_SETTINGS[key]["value_type"] == "boolean":
        text = str(value).strip().lower()
        if text not in ("true", "false"):
            raise ValueError(f"{key} must be true or false")
        return text
    if key in _NUMBERS:
        lowest, highest, may_be_empty = _NUMBERS[key]
        text = "" if value is None else str(value).strip()
        if text == "" and may_be_empty:
            return ""
        if text not in {str(number) for number in range(lowest, highest + 1)}:
            raise ValueError(f"{key} must be a number from {lowest} to {highest}")
        return text
    if key in _CHOICES:
        text = str(value).strip().lower() if isinstance(value, str) else ""
        if text not in _CHOICES[key]:
            raise ValueError(f"{key} must be one of: {', '.join(_CHOICES[key])}")
        return text
    text = value.strip() if isinstance(value, str) else ""
    if EDITABLE_SETTINGS[key]["value_type"] == "timezone":
        try:
            ZoneInfo(text)
        except (ValueError, OSError, ZoneInfoNotFoundError):
            raise ValueError("Choose a time zone such as America/New_York") from None
        return text
    if not text or len(text) > _MAX_NAME_LENGTH:
        raise ValueError(f"{key} must be 1 to {_MAX_NAME_LENGTH} characters")
    return text


def set_setting(db: Session, key: str, value: str) -> AppSetting:
    """Store an already normalized value."""
    from services.audit import record_change

    row = get_setting(db, key)
    before = {"key": key, "value": row.value}
    row.value = value
    db.add(row)
    db.commit()
    db.refresh(row)
    record_change(
        db, "setting", "update", entity_id=key, before=before, after={"key": key, "value": value}
    )
    return row
