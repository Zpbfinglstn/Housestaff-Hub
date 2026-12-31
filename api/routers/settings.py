"""Chief-only settings: the editable values and the passwords.

The AI provider has its own routes, in routers/ai.py, and so has the backup, in
routers/backup_download.py.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from config import settings
from crud import documents as crud_documents
from crud import fellows as crud_fellows
from crud import settings as crud_settings
from database import get_db
from routers.auth import confirm_chief_password, password_turn
from schemas import (
    AppSettingListResponse,
    AppSettingResponse,
    AppSettingUpdateRequest,
    PasswordChangeRequest,
    StorageLimitsRequest,
    StorageResponse,
)
from services import auth_service, phi_guard, upload_limits
from services.caller import request_caller

router = APIRouter()


@router.get("", response_model=AppSettingListResponse)
def list_settings(db: Session = Depends(get_db)):
    return AppSettingListResponse(settings=crud_settings.list_settings(db))


@router.post("/password", dependencies=[password_turn])
def change_password(
    body: PasswordChangeRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Change either shared password. The chief confirms with the password they
    signed in with: the shared chief one, or that of their own login."""
    confirm_chief_password(request, db, body.current_password)
    try:
        auth_service.set_password(db, body.role, body.new_password)
    except auth_service.PasswordRejected as error:
        raise HTTPException(status_code=422, detail=f"The new password {error}")
    if body.role == auth_service.CHIEF and request_caller(request).account_id is None:
        # Every shared chief session just ended; keep the one that made the change.
        auth_service.set_session_cookie(response, db, auth_service.CHIEF, request)
    return {"message": f"The {body.role} password was changed"}


@router.get("/storage", response_model=StorageResponse)
def get_storage(db: Session = Depends(get_db)):
    """The upload limits, and how much of them is in use."""
    limits, used = upload_limits.current(db), upload_limits.usage()
    return StorageResponse(
        max_file_mb=limits.file_mb,
        max_total_mb=limits.total_mb,
        file_ceiling_mb=upload_limits.FILE_CEILING_MB,
        total_ceiling_mb=upload_limits.TOTAL_CEILING_MB,
        library_bytes=used["library"],
        documents_bytes=used["documents"],
        disk_free_bytes=max(0, upload_limits.disk_free()),
        trainee_bytes=crud_documents.trainee_use(db)[0],
        trainee_max_bytes=limits.trainee_bytes,
    )


@router.put("/storage", response_model=StorageResponse)
def update_storage(body: StorageLimitsRequest, db: Session = Depends(get_db)):
    """Counts from the next upload. A total below what is in use deletes nothing."""
    upload_limits.save(db, upload_limits.Limits(body.max_file_mb, body.max_total_mb))
    return get_storage(db)


@router.get("/{key}", response_model=AppSettingResponse)
def get_setting(key: str, db: Session = Depends(get_db)):
    if key not in crud_settings.EDITABLE_SETTINGS:
        raise HTTPException(status_code=404, detail="Setting not found")
    return crud_settings.get_setting(db, key)


@router.put("/{key}", response_model=AppSettingResponse)
def update_setting(key: str, body: AppSettingUpdateRequest, db: Session = Depends(get_db)):
    if key not in crud_settings.EDITABLE_SETTINGS:
        raise HTTPException(status_code=404, detail="Setting not found")
    try:
        value = crud_settings.normalize(key, body.value)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    if crud_settings.EDITABLE_SETTINGS[key]["value_type"] == "string":
        # Setting values (program_name) are free text: identifiers tier.
        phi_guard.require_clean(value, phi_guard.IDENTIFIERS)
    if key == "shared_fellow_login" and value == "false":
        auth_service.end_shared_sessions(db, auth_service.FELLOW)
    if key == "academic_year_start_month":
        crud_fellows.use_start_month(db, int(value))
    row = crud_settings.set_setting(db, key, value)  # commits all of it
    if key == "time_zone":
        settings.TZ = value  # one worker, so this is the whole app
    return row
