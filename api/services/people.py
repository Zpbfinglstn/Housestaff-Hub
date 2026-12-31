"""What the app needs to know about a person's place in training.

The only code that decides anything by ``Fellow.training_year``. That column is
the level on the day in ``training_year_as_of``. Everybody goes up one level at
the start of each academic year, which is worked out here whenever it is asked
for: no job has to run on the first of the month, and past and future days get
the right level. The academic year itself lives in ``services/call_logic.py``;
levels move with it, so the setting ``academic_year_start_month`` moves both.
"""

from datetime import date

from models import Fellow
from services import call_logic

# The role of the program's own trainees, whatever the program calls them.
TRAINEE = "fellow"

# The setting ``academic_year_start_month``, kept in memory like the time zone:
# read at the start and when the chief changes it (one worker is the whole
# app). The value itself lives in call_logic, the only place that needs it.
DEFAULT_START_MONTH = call_logic.DEFAULT_START_MONTH


def use_start_month(month: int) -> None:
    call_logic.use_start_month(month)


def level_year(day: date) -> int:
    """The calendar year in which the academic year of ``day`` began. Nobody's
    level changes within one."""
    return day.year if day.month >= call_logic.start_month() else day.year - 1


def is_trainee(person: Fellow) -> bool:
    return person.role == TRAINEE


def training_level(person: Fellow, on: date) -> int | None:
    """The training level on that day; None when there is none (yet)."""
    if person.training_year is None or person.training_year_as_of is None:
        return person.training_year
    level = person.training_year + level_year(on) - level_year(person.training_year_as_of)
    return level if level >= 1 else None


def set_level(person: Fellow, level: int | None, today: date) -> None:
    """``level`` is what the person is today. Nothing changes if that is so already."""
    if (level != training_level(person, today)
            or (level is not None and person.training_year_as_of is None)):
        person.training_year = level
        person.training_year_as_of = None if level is None else today


def is_finishing(person: Fellow, final_level: int | None, today: date) -> bool:
    """An active trainee past the program's last level: the chief has to decide."""
    level = training_level(person, today)
    return bool(final_level and level and level > final_level
                and person.active and is_trainee(person))


def has_level(person: Fellow, levels: list[int], on: date) -> bool:
    """Whether the person is at one of ``levels`` that day. No levels: everyone."""
    return not levels or training_level(person, on) in levels
