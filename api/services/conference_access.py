"""What trainees may change on a conference session.

``services/access_policy.py`` lets trainees reach two session writes; this
decides field by field. Two switches on the series, and nothing else, open
anything. An entry without a series and an archived series stay closed. A
trainee with an own login needs the switch and has to be one of the presenters.
"""

from fastapi import HTTPException

from models import ConferenceSeries, ConferenceSession
from services.caller import CHIEF, Caller

# A trainee adds a talk or a few, not a program: what one login can make the server
# store, and everybody else load, stays bounded. The chief has no such limit.
TRAINEE_DATES = 20
TRAINEE_SERIES_SESSIONS = 1000

MATERIAL = frozenset({"title", "links", "article_ids"})
SCHEDULING = frozenset({"date", "presenters"})


def _not_theirs(caller: Caller, row: ConferenceSession | None) -> bool:
    return (row is not None and caller.only_for_self
            and caller.person_id not in {p.fellow_id for p in row.presenters})


def editable_fields(caller: Caller, series: ConferenceSeries | None,
                    row: ConferenceSession | None = None) -> frozenset[str]:
    """The fields a trainee may change here. Meaningless for the chief, who may all."""
    if caller.role == CHIEF:
        return MATERIAL | SCHEDULING
    if series is None or series.archived or _not_theirs(caller, row):
        return frozenset()
    return (MATERIAL if series.trainees_can_edit else frozenset()) | (
        SCHEDULING if series.trainees_can_schedule else frozenset())


def require(caller: Caller, series: ConferenceSeries | None, fields,
            row: ConferenceSession | None = None) -> None:
    """403 unless the caller may change every one of ``fields``. ``row``: the
    existing session, when there is one."""
    if caller.role == CHIEF:
        return
    if not set(fields) <= editable_fields(caller, series):
        raise HTTPException(status_code=403, detail="Only a chief can change this")
    if _not_theirs(caller, row):
        raise HTTPException(status_code=403, detail="You can only change sessions you present")


def require_room(caller: Caller, adding: int, there: int) -> None:
    """422 when a trainee adds a lot at once, or to a conference that has plenty."""
    if caller.role == CHIEF:
        return
    if adding > TRAINEE_DATES:
        raise HTTPException(status_code=422, detail=f"Add at most {TRAINEE_DATES} dates at a time")
    if there + adding > TRAINEE_SERIES_SESSIONS:
        raise HTTPException(
            status_code=422, detail="This conference has too many dates already. Ask your chief")


def require_presenting(caller: Caller, presenter_ids) -> None:
    """A new session made with an own login has to be the caller's own."""
    if caller.only_for_self and caller.person_id not in presenter_ids:
        raise HTTPException(status_code=403, detail="You can only add sessions you present")
