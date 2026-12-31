"""The shared drive: everybody reads, only a chief changes anything. With the setting
``trainee_document_uploads`` trainees may add files, but nothing more; the access
policy refuses them while it is off.

An upload is one file per request, sent as the plain request body: it goes from
the network straight to its place on the disk, never as a whole into memory or
through a temporary copy. Its name travels in a header, not in the address, which
proxies write to their logs.
"""

import json
import uuid
from pathlib import Path
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from crud import documents as crud
from crud import settings as crud_settings
from database import get_db
from models import DocumentFile
from schemas import (
    DocumentFileResponse,
    DocumentFileUpdateRequest,
    DocumentFolderCreateRequest,
    DocumentFolderResponse,
    DocumentFolderUpdateRequest,
    DocumentHeldResponse,
    DocumentListResponse,
    DocumentUploaderResponse,
    DocumentUploadResponse,
    RecordId,
)
from services import document_check, phi_guard, storage, upload_limits
from services.access_policy import request_role
from services.caller import CHIEF, Caller, request_caller

router = APIRouter()

ACKNOWLEDGED = "no-protected-patient-information"
_WRITE_SIZE = 1024 * 1024
_ROOM_CHECK = 16 * 1024 * 1024


# ── Answers ───────────────────────────────────────────
def _check_response(file: DocumentFile) -> dict:
    detail = json.loads(file.check_detail)
    return {
        "status": file.check_status,
        "found": document_check.kinds(detail["rules"]),
        "notes": [document_check.NOTES[note] for note in detail["notes"]],
    }


def _uploader_response(file: DocumentFile) -> DocumentUploaderResponse:
    return DocumentUploaderResponse(role=file.uploader_role, name=file.uploader_name)


def _file_response(file: DocumentFile, chief: bool) -> DocumentFileResponse:
    return DocumentFileResponse(
        id=file.id, folder_id=file.folder_id, name=file.name, size_bytes=file.size_bytes,
        is_pdf=file.is_pdf, created_at=file.created_at,
        # That a chief overrode a warning is between them and the change log.
        check=_check_response(file) if chief else None,
        uploader=_uploader_response(file) if chief else None,
    )


def _held_response(file: DocumentFile) -> DocumentHeldResponse:
    """A name that itself trips the check is not repeated, only its ending."""
    named = bool(phi_guard.find_all(file.name, phi_guard.IDENTIFIERS))
    return DocumentHeldResponse(
        id=file.id, folder_id=file.folder_id, name=None if named else file.name,
        extension=crud.extension_of(file.name), size_bytes=file.size_bytes,
        created_at=file.created_at, expires_at=crud.expires_at(file),
        check=_check_response(file), uploader=_uploader_response(file),
    )


def _trainees_can_upload(db: Session) -> bool:
    return crud_settings.get_value(db, "trainee_document_uploads")


@router.get("", response_model=DocumentListResponse)
def list_documents(request: Request, db: Session = Depends(get_db)):
    """All folders and files at once: the page sorts, searches and walks them itself."""
    chief = request_role(request) == CHIEF
    limits, trainees = upload_limits.current(db), _trainees_can_upload(db)
    return DocumentListResponse(
        folders=[DocumentFolderResponse.model_validate(row) for row in crud.list_folders(db)],
        files=[_file_response(row, chief) for row in crud.list_files(db)],
        held=[_held_response(row) for row in crud.list_held(db)] if chief else [],
        can_upload=chief or trainees,
        trainees_can_upload=trainees,
        max_file_mb=limits.file_mb,
        max_depth=crud.MAX_DEPTH,
    )


# ── Upload ────────────────────────────────────────────
def _file_name(request: Request) -> str:
    try:
        name = unquote(request.headers.get("x-file-name", ""), errors="strict").strip()
    except UnicodeDecodeError:
        name = ""
    if not name:
        raise HTTPException(status_code=422, detail="The name of the file is missing")
    return crud.clean_name(name)


def _begin(db: Session, folder_id: str | None, declared: int):
    """Everything that can be refused before the first byte is read."""
    crud.purge_abandoned(db)
    crud.get_folder(db, folder_id)
    crud.require_free_place(db)
    limits = upload_limits.current(db)
    db.commit()  # hold no database connection during the upload
    if declared > limits.file_bytes:
        raise upload_limits.too_large(limits)
    upload_limits.require_room(limits, declared)
    storage.make_dirs()
    part = storage.documents_dir() / f"{uuid.uuid4().hex}.part"
    return limits, part, part.open("xb")


def _reserve(db: Session, part: Path, declared: int, limits: upload_limits.Limits) -> None:
    """Room for an upload by a trainee, out of what trainees may use together."""
    if not declared:
        raise HTTPException(status_code=411, detail="The size of the file is missing")
    crud.reserve_for_trainee(db, part, declared, limits)
    db.commit()  # as in _begin


async def _receive(request: Request, target, limits: upload_limits.Limits,
                   reserved: int | None) -> tuple[int, bytes]:
    """Write the body to ``target``; returns its size and first bytes."""
    size, head, waiting, next_check = 0, b"", bytearray(), _ROOM_CHECK
    async for chunk in request.stream():
        size += len(chunk)
        if size > limits.file_bytes:
            raise upload_limits.too_large(limits)
        if reserved is not None and size > reserved:
            raise HTTPException(status_code=400, detail="The file is larger than announced")
        if len(head) < 8:
            head = (head + chunk)[:8]
        waiting += chunk
        if len(waiting) >= _WRITE_SIZE:
            await run_in_threadpool(target.write, bytes(waiting))
            waiting.clear()
        if size >= next_check:  # other uploads and backups use the disk as well
            await run_in_threadpool(upload_limits.require_room, limits)
            next_check += _ROOM_CHECK
    await run_in_threadpool(target.write, bytes(waiting))
    return size, head


@router.post("/files", response_model=DocumentUploadResponse, status_code=201)
async def upload_file(
    request: Request,
    folder_id: RecordId | None = Query(None),
    db: Session = Depends(get_db),
):
    if request.headers.get("x-acknowledged") != ACKNOWLEDGED:
        raise HTTPException(
            status_code=422,
            detail="Confirm first that this file contains no protected patient information")
    name, uploader = _file_name(request), request_caller(request)
    length = request.headers.get("content-length", "")
    declared = int(length) if length.isdecimal() else 0
    limits, part, target = await run_in_threadpool(_begin, db, folder_id, declared)
    try:
        with target:
            if uploader.role != CHIEF:
                await run_in_threadpool(_reserve, db, part, declared, limits)
            size, head = await _receive(
                request, target, limits, None if uploader.role == CHIEF else declared)
        if not size:
            raise HTTPException(status_code=400, detail="The file is empty")
        file = await run_in_threadpool(_finish, db, part, name, folder_id, size, head, uploader)
    except ClientDisconnect:  # nobody is left to read the answer
        raise HTTPException(status_code=400, detail="The upload was interrupted") from None
    except OSError:  # nearly always a full disk
        raise HTTPException(status_code=507, detail="The server could not store the file") from None
    finally:
        part.unlink(missing_ok=True)
        crud.free_reservation(part)
    held = file.status == crud.HELD
    # A trainee too learns what the check of their own file said, this once.
    return DocumentUploadResponse(
        held=_held_response(file) if held else None,
        file=None if held else _file_response(file, chief=True),
    )


def _finish(db: Session, part: Path, name: str, folder_id: str | None, size: int, head: bytes,
            uploader: Caller):
    extension = crud.extension_of(name)
    try:
        check = document_check.check_file(part, extension)
    except document_check.CheckerBusy:
        raise HTTPException(
            status_code=503, detail="Other files are being checked. Try again shortly")
    if uploader.role != CHIEF and not _trainees_can_upload(db):  # switched off meanwhile
        raise HTTPException(status_code=403, detail="Only a chief can do this")
    return crud.add_file(
        db, part, name=name, folder_id=folder_id, size=size, check=check, uploader=uploader,
        is_pdf=extension == "pdf" and head.startswith(b"%PDF-"),
    )


@router.post("/files/{file_id}/release", response_model=DocumentFileResponse)
def release_file(file_id: str, db: Session = Depends(get_db)):
    """"Upload anyway", after the warning."""
    return _file_response(crud.release_file(db, crud.get_file(db, file_id, held=True)), chief=True)


# ── Files ─────────────────────────────────────────────
@router.get("/files/{file_id}/download")
def download_file(file_id: str, db: Session = Depends(get_db)):
    """Always as a download of unknown type: nothing here may run in the browser."""
    file = crud.get_file(db, file_id)
    return FileResponse(crud.content_path(file), media_type="application/octet-stream",
                        filename=file.name, content_disposition_type="attachment")


@router.get("/files/{file_id}/preview")
def preview_file(file_id: str, db: Session = Depends(get_db)):
    """PDFs only: browsers show them in a viewer of their own."""
    file = crud.get_file(db, file_id)
    if not file.is_pdf:
        raise HTTPException(status_code=415, detail="Only PDF files can be shown. Download this one")
    return FileResponse(crud.content_path(file), media_type="application/pdf",
                        filename=file.name, content_disposition_type="inline")


@router.put("/files/{file_id}", response_model=DocumentFileResponse)
def update_file(file_id: str, body: DocumentFileUpdateRequest, db: Session = Depends(get_db)):
    """Rename or move. ``folder_id: null`` moves to the top."""
    changes = body.model_dump(exclude_unset=True)
    if changes.get("name", "") is None:
        raise HTTPException(status_code=422, detail="A file needs a name")
    return _file_response(crud.update_file(db, crud.get_file(db, file_id), changes), chief=True)


@router.delete("/files/{file_id}")
def delete_file(file_id: str, db: Session = Depends(get_db)) -> dict[str, str]:
    """Also "Cancel" for a file on hold."""
    crud.delete_file(db, crud.get_file(db, file_id, held=True))
    return {"message": "File deleted"}


# ── Folders ───────────────────────────────────────────
@router.post("/folders", response_model=DocumentFolderResponse, status_code=201)
def create_folder(body: DocumentFolderCreateRequest, db: Session = Depends(get_db)):
    return crud.create_folder(db, body.name, body.parent_id)


@router.put("/folders/{folder_id}", response_model=DocumentFolderResponse)
def update_folder(folder_id: str, body: DocumentFolderUpdateRequest, db: Session = Depends(get_db)):
    changes = body.model_dump(exclude_unset=True)
    if changes.get("name", "") is None:
        raise HTTPException(status_code=422, detail="A folder needs a name")
    return crud.update_folder(db, crud.get_folder(db, folder_id), changes)


@router.delete("/folders/{folder_id}")
def delete_folder(folder_id: str, db: Session = Depends(get_db)) -> dict[str, int]:
    """With everything in it; returns how many folders and files that were."""
    return crud.delete_folder(db, crud.get_folder(db, folder_id))
