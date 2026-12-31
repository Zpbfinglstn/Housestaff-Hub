"""Once a day: make the conference sessions that came within reach, and delete
uploaded documents the chief left undecided.

Also done at every start. A server that runs for months without a restart would
otherwise run out of dates.
"""

import asyncio
import logging

from starlette.concurrency import run_in_threadpool

from crud import conferences, documents
from database import SessionLocal
from services import clock, demo

logger = logging.getLogger(__name__)

_DAY = 24 * 60 * 60


def top_up() -> None:
    with SessionLocal() as db:
        conferences.top_up(db, clock.today())


def purge_documents() -> None:
    with SessionLocal() as db:
        documents.purge_abandoned(db)


async def every_day() -> None:
    while True:
        await asyncio.sleep(_DAY)
        try:
            await run_in_threadpool(top_up)
        except Exception:
            logger.exception("conference sessions could not be topped up; trying again tomorrow")
        try:
            await run_in_threadpool(purge_documents)
        except Exception:
            logger.exception("undecided documents could not be deleted; trying again tomorrow")
        try:
            await run_in_threadpool(demo.remove_old)
        except Exception:
            logger.exception("old demos could not be deleted; trying again tomorrow")
