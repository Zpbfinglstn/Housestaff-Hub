"""Settings, Backup: everything in one file, for a chief who enters their password again.

Under /api/settings, which the access policy keeps for the chief. Restoring stays a
command on the server (``manage restore``).
"""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.types import Receive, Scope, Send

from database import SessionLocal, get_db
from models import AuditLog
from routers.auth import confirm_chief_password, password_turn
from schemas import BackupDownloadRequest, BackupStatusResponse, BackupTicketResponse
from services import auth_service, backup, backup_download, demo, storage, upload_limits
from services.audit import record_change
from services.caller import request_caller

router = APIRouter()


def _owner(request: Request) -> tuple:
    caller = request_caller(request)
    return caller.role, caller.account_id


def _log(action: str, **details) -> None:
    with SessionLocal() as db:
        record_change(db, "backup", action, after=details)


def _refuse_in_demo() -> None:
    """The access policy refuses it already. This would be the demo's data."""
    if storage.demo_id():
        raise HTTPException(status_code=403, detail=demo.REFUSED)


@router.get("/backup", response_model=BackupStatusResponse)
def backup_status(db: Session = Depends(get_db)):
    last = (db.query(AuditLog.created_at)
            .filter(AuditLog.entity == "backup", AuditLog.action == "download")
            .order_by(AuditLog.created_at.desc()).first())
    try:
        size, problem = backup.size_of(backup.configured_data_dir()), None
    except backup.BackupError as error:
        size, problem = None, str(error)
    return BackupStatusResponse(
        last_downloaded_at=last[0] if last else None, size_bytes=size, unavailable=problem,
        downloading=backup_download.running())


@router.post("/backup", response_model=BackupTicketResponse, status_code=201,
             dependencies=[password_turn])
def prepare_backup(body: BackupDownloadRequest, request: Request, db: Session = Depends(get_db)):
    """Check the password and copy the database. The browser then fetches the file."""
    _refuse_in_demo()
    client = auth_service.client_key(request.client.host if request.client else None)
    try:
        confirm_chief_password(request, db, body.password)
    except HTTPException as error:
        if error.status_code == 403:  # somebody at an open session may be guessing
            _log("refused", client=client)
        raise
    try:
        data_dir = backup.configured_data_dir()
        if upload_limits.disk_free() < backup.database_size(data_dir):
            raise HTTPException(
                status_code=507,
                detail="The server does not have enough free disk space to prepare a backup")
        download = backup_download.prepare(data_dir, _owner(request))
    except backup_download.Busy:
        raise HTTPException(
            status_code=409,
            detail="A backup is being downloaded already. Try again when it has finished, or in "
                   "a minute if it never started")
    except backup.BackupError as error:
        raise HTTPException(status_code=409, detail=f"No backup is possible here: {error}")
    except (OSError, sqlite3.Error):
        raise HTTPException(status_code=507, detail="The server could not prepare the backup")
    return BackupTicketResponse(url=f"/api/settings/backup/{download.ticket}")


class _BackupResponse(StreamingResponse):
    """Cleans up after itself, however it ends."""

    def __init__(self, download: backup_download.Download) -> None:
        super().__init__(download.blocks(), media_type="application/gzip", headers={
            "Content-Disposition": f'attachment; filename="{backup.file_name()}"'})
        self._download = download

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._download.close()
        if self._download.complete:  # it also returns when the browser went away
            await run_in_threadpool(_log, "download", size_bytes=self._download.sent)


@router.get("/backup/{ticket}")
def download_backup(ticket: str, request: Request):
    _refuse_in_demo()
    download = backup_download.take(ticket, _owner(request))
    if download is None:
        raise HTTPException(
            status_code=404, detail="This download has expired. Start it again in Settings")
    try:
        client = auth_service.client_key(request.client.host if request.client else None)
        _log("start", client=client)
        return _BackupResponse(download)
    except BaseException:
        download.close()
        raise
