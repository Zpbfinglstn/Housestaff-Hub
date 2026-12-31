"""What day it is for the program.

"Today", "upcoming" and "expired" follow the time zone in the ``TZ`` setting,
not the server clock's: containers run on UTC, where a US evening is already
tomorrow. Everything that needs the current date calls ``clock.today()``.
Timestamps stay in UTC; the browser shows them in the same time zone.
"""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from config import settings


def _now() -> datetime:
    return datetime.now(timezone.utc)


def today() -> date:
    return _now().astimezone(ZoneInfo(settings.TZ)).date()
