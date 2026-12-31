"""Draft and publish call months (prefix /api/call). Chief only, reads included.

What a draft hides, and from whom, is in ``services/drafts.py``.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session

from crud import call_months as crud_months
from database import get_db
from schemas import CallDate, CallMonthListResponse, CallMonthResponse, CallMonthUpdateRequest
from services import call_logic, clock

router = APIRouter()


@router.get("/months", response_model=CallMonthListResponse)
def list_months(
    start: CallDate | None = None,
    end: CallDate | None = None,
    db: Session = Depends(get_db),
):
    """Every month touching the range; default: the current academic year."""
    year_start, year_end = call_logic.academic_year(start or end or clock.today())
    start, end = start or year_start, end or year_end
    if start > end:
        raise HTTPException(status_code=422, detail="start must be on or before end")
    return CallMonthListResponse(months=crud_months.overview(db, start, end))


@router.put("/months/{year}/{month}", response_model=CallMonthResponse)
def set_month_status(
    year: Annotated[int, Path(ge=call_logic.FIRST_YEAR, le=call_logic.LAST_YEAR)],
    month: Annotated[int, Path(ge=1, le=12)],
    request: CallMonthUpdateRequest,
    db: Session = Depends(get_db),
):
    crud_months.set_status(db, year, month, request.status)
    return crud_months.overview(db, *crud_months.month_bounds(year, month))[0]
