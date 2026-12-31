"""Enter and leave Demo Mode, for this browser's session only. Chiefs only, like
every write that is not on the trainees' list. See services/demo.py."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from crud import settings as crud_settings
from database import get_db
from services import auth_service, demo, upload_limits
from services.caller import request_caller

router = APIRouter()


@router.post("/enter")
def enter(request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, str]:
    """Always a fresh demo, also for somebody who is in one."""
    if not crud_settings.get_value(db, "demo_mode_button"):
        raise HTTPException(status_code=403, detail="Demo Mode is switched off in Settings")
    if upload_limits.disk_is_low():
        raise HTTPException(status_code=507, detail=upload_limits.NO_DISK_SPACE)
    trainee_word = crud_settings.get_value(db, "trainee_word")
    db.commit()  # hold no database connection while the sample data is written
    demo.close(request_caller(request).demo)
    auth_service.set_session_demo(response, request, demo.create(trainee_word))
    return {"message": "Demo Mode is on"}


@router.post("/exit")
def leave(request: Request, response: Response) -> dict[str, str]:
    demo.close(request_caller(request).demo)
    auth_service.set_session_demo(response, request, None)
    return {"message": "Demo Mode is off"}
