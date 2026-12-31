"""Bounded upload reading and PDF storage."""

import os
import re
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from services import storage, upload_limits

_CHUNK = 1024 * 1024
_PDF_MAGIC = b"%PDF-"
# Stored names are always random; nothing else is ever served.
STORED_NAME = re.compile(r"[0-9a-f]{32}\.pdf")
_taking_room = threading.Lock()


def iter_capped(file: UploadFile, max_bytes: int) -> Iterator[bytes]:
    """Yield the upload in chunks; 413 as soon as it exceeds ``max_bytes``."""
    total = 0
    while chunk := file.file.read(_CHUNK):
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail="File is too large")
        yield chunk


def purge_abandoned(db: Session, max_age: float = 24 * 3600) -> int:
    """Delete uploads that never became part of an article.

    Somebody uploaded a PDF, looked at the preview and left. Nothing shows or
    deletes such a file, so it would stay forever. A file that any article
    ever used, according to the change log, is kept.
    """
    from models import Article, AuditLog

    upload_dir = storage.library_dir()
    removed = 0
    for path in upload_dir.iterdir() if upload_dir.is_dir() else ():
        half = path.suffix == ".part"  # left by a crash in the middle of an upload
        if path.is_symlink() or not (half or STORED_NAME.fullmatch(path.name)):
            continue
        try:
            if time.time() - path.stat().st_mtime < max_age:
                continue
        except FileNotFoundError:
            continue
        used = not half and (
            db.query(Article.id).filter(Article.pdf_url == f"/api/files/{path.name}").first()
            or db.query(AuditLog.id)
            .filter(AuditLog.entity == "article",
                    AuditLog.after.contains(path.name) | AuditLog.before.contains(path.name))
            .first()
        )
        if not used:
            path.unlink(missing_ok=True)
            removed += 1
    return removed


def _take_room(target, size: int) -> None:
    """Give the file its full size at once, so that the next upload counts it."""
    if hasattr(os, "posix_fallocate"):  # not on macOS
        os.posix_fallocate(target.fileno(), 0, size)
    else:
        target.truncate(size)


def receive_pdf(file: UploadFile, limits: upload_limits.Limits) -> Path:
    """Check and spool an uploaded PDF; returns a ``.part`` file.

    The caller inspects it, then calls :func:`publish` to make it servable or
    :func:`discard` to drop it. The user's file name is never kept.
    """
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Only PDF files are accepted")
    magic = file.file.read(len(_PDF_MAGIC))
    if not magic:
        raise HTTPException(status_code=400, detail="The file is empty")
    if magic != _PDF_MAGIC:
        raise HTTPException(status_code=415, detail="Only PDF files are accepted")
    size = file.file.seek(0, os.SEEK_END)
    file.file.seek(0)
    if size > limits.file_bytes:
        raise upload_limits.too_large(limits)

    upload_dir = storage.library_dir()
    upload_dir.mkdir(parents=True, exist_ok=True)
    part = upload_dir / f"{uuid.uuid4().hex}.part"
    try:
        with part.open("xb") as target:
            with _taking_room:  # or several at once would each find the same room
                upload_limits.require_room(limits, size)
                _take_room(target, size)
            for chunk in iter_capped(file, limits.file_bytes):
                target.write(chunk)
    except OSError:  # nearly always a full disk
        discard(part)
        raise HTTPException(status_code=507, detail=upload_limits.NO_DISK_SPACE) from None
    except BaseException:
        discard(part)
        raise
    return part


def publish(part: Path) -> str:
    """Give an accepted upload its servable name and return that name."""
    final = part.with_suffix(".pdf")
    os.replace(part, final)
    return final.name


def discard(part: Path) -> None:
    part.unlink(missing_ok=True)


def remove_stored_pdf(pdf_url: str | None) -> bool:
    """Delete the stored file an article's ``pdf_url`` points at.

    Path-safe: only names this app generated (``STORED_NAME``) directly under
    the library's folder are touched; external links, other names, symlinks and
    missing files are left alone. Returns ``True`` when a file was removed.
    """
    if not pdf_url or not pdf_url.startswith("/api/files/"):
        return False
    name = pdf_url[len("/api/files/"):]
    if not STORED_NAME.fullmatch(name):
        return False
    upload_dir = storage.library_dir()
    path = upload_dir / name
    if path.is_symlink() or not path.is_file():
        return False
    try:
        if path.resolve().parent != upload_dir.resolve():
            return False
    except OSError:
        return False
    path.unlink(missing_ok=True)
    return True
