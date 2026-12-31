"""Folders and files of the Documents page.

A file is received into ``<random>.part``, checked, and then becomes ``<random>``
(ready) or ``<random>.held`` (the chief has to decide). Only ready files are ever
listed for trainees or served to anybody.

While the chief allows it, trainees may upload too. They share limits of their own,
so that they cannot use up what the chief needs.

The app is one process, so a lock is enough to keep names unique and folders
free of loops.
"""

import json
import logging
import os
import re
import threading
import time
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from models import DocumentFile, DocumentFolder
from services import document_check, phi_guard, storage, upload_limits
from services.audit import record_change, record_changes
from services.caller import CHIEF, Caller
from services.document_check import FLAGGED, Check

logger = logging.getLogger(__name__)

HELD, READY = "held", "ready"
MAX_DEPTH = 8
MAX_FOLDERS = 1_000
MAX_FILES = 10_000
MAX_NAME = 200
# A flagged file nobody decided on, or half an upload, is deleted after this.
ABANDONED_AFTER = 24 * 3600
# One from a trainee: the chief was not there when it was uploaded.
TRAINEE_HELD_FOR = 14 * 24 * 3600
# For all trainees together; Settings, Documents says these numbers too. Their
# share of the storage is ``upload_limits.Limits.trainee_bytes``.
MAX_TRAINEE_FILES = 5_000
MAX_TRAINEE_HELD = 20

_lock = threading.RLock()
# Uploads by trainees that are on their way: name of the part, announced size.
# Trainees are never in a demo, so these all belong to the real data.
_arriving: dict[str, int] = {}
_STORED = re.compile(r"[0-9a-f]{32}")
_HALF = re.compile(r"[0-9a-f]{32}\.(part|held)")


# ── Names ─────────────────────────────────────────────
def clean_name(raw: str) -> str:
    """A file name that is safe to show and to download under.

    No folders, no control characters, and none of the invisible ones that turn
    "gpj.exe" around. It is never used as a path.
    """
    name = re.split(r"[/\\]", unicodedata.normalize("NFC", raw))[-1]
    name = "".join(char for char in name if unicodedata.category(char)[0] != "C")
    stem, dot, extension = " ".join(name.split()).strip(". ").rpartition(".")
    if not dot:
        stem, extension = extension, ""
    ending = f".{extension[:20]}" if extension else ""
    return (stem[:MAX_NAME - len(ending)] + ending) or "Untitled"


def extension_of(name: str) -> str:
    """In lower case; empty unless it looks like one (and holds no number)."""
    ending = name.rpartition(".")[2].lower() if "." in name else ""
    return ending if re.fullmatch(r"(?=.*[a-z])[a-z0-9]{1,8}", ending) and not re.search(
        r"\d{3}", ending) else ""


def _name_rules(name: str) -> list[str]:
    return phi_guard.find_all(name, phi_guard.IDENTIFIERS)


def name_for_log(name: str) -> str:
    """The change log must not keep an identifier for ever."""
    if not _name_rules(name):
        return name
    ending = extension_of(name)
    return "(name withheld)" + (f".{ending}" if ending else "")


def _free_name(wanted: str, taken: set[str]) -> str:
    """``wanted``, or "plan (2).pdf" when a neighbour already has that name."""
    if wanted.casefold() not in taken:
        return wanted
    stem, dot, extension = wanted.rpartition(".")
    if not dot:
        stem, extension = wanted, ""
    number = 2
    while True:
        name = f"{stem} ({number}){dot}{extension}"
        if name.casefold() not in taken:
            return name
        number += 1


def _file_names(db: Session, folder_id: str | None, except_id: str | None = None) -> set[str]:
    """Without files on hold: a "(2)" would tell a trainee that there is one."""
    rows = db.query(DocumentFile.id, DocumentFile.name).filter(
        DocumentFile.folder_id == folder_id, DocumentFile.status == READY)
    return {name.casefold() for file_id, name in rows if file_id != except_id}


# ── Folders ───────────────────────────────────────────
def get_folder(db: Session, folder_id: str | None) -> DocumentFolder | None:
    """None for the top level; 404 when the folder does not exist (any more)."""
    if folder_id is None:
        return None
    folder = db.get(DocumentFolder, folder_id)
    if folder is None:
        raise HTTPException(status_code=404, detail="This folder does not exist any more")
    return folder


def list_folders(db: Session) -> list[DocumentFolder]:
    return db.query(DocumentFolder).order_by(DocumentFolder.name).all()


def _path(db: Session, folder_id: str | None) -> list[str]:
    """Names from the top down to the folder."""
    names: list[str] = []
    while folder_id is not None and len(names) <= MAX_DEPTH:
        folder = db.get(DocumentFolder, folder_id)
        names.insert(0, folder.name)
        folder_id = folder.parent_id
    return names


def _place(db: Session, folder_id: str | None) -> str:
    return " / ".join(["Documents", *_path(db, folder_id)])


def _below(folders: list[DocumentFolder], folder_id: str) -> list[list[str]]:
    """The ids of the folder and everything in it, level by level."""
    children = defaultdict(list)
    for folder in folders:
        children[folder.parent_id].append(folder.id)
    levels = [[folder_id]]
    # pop: even a loop in a damaged database ends.
    while below := [child for parent in levels[-1] for child in children.pop(parent, ())]:
        levels.append(below)
    return levels


def _check_folder(db: Session, name: str, parent_id: str | None, height: int = 1,
                  except_id: str | None = None) -> None:
    get_folder(db, parent_id)
    if len(_path(db, parent_id)) + height > MAX_DEPTH:
        raise HTTPException(
            status_code=409, detail=f"Folders can be at most {MAX_DEPTH} levels deep")
    for folder in db.query(DocumentFolder).filter(DocumentFolder.parent_id == parent_id):
        if folder.id != except_id and folder.name.casefold() == name.casefold():
            raise HTTPException(status_code=409, detail="A folder with this name is already here")


def create_folder(db: Session, name: str, parent_id: str | None) -> DocumentFolder:
    with _lock:
        if db.query(DocumentFolder).count() >= MAX_FOLDERS:
            raise HTTPException(status_code=409, detail=f"At most {MAX_FOLDERS} folders are possible")
        _check_folder(db, name, parent_id)
        folder = DocumentFolder(name=name, parent_id=parent_id)
        db.add(folder)
        db.commit()
    record_change(db, "document_folder", "create", after=_folder_entry(db, folder))
    return folder


def update_folder(db: Session, folder: DocumentFolder, changes: dict) -> DocumentFolder:
    with _lock:
        before = _folder_entry(db, folder)
        name = changes.get("name", folder.name)
        parent_id = changes.get("parent_id", folder.parent_id)
        levels = _below(list_folders(db), folder.id)
        if any(parent_id in level for level in levels):
            raise HTTPException(status_code=409, detail="A folder cannot be moved into itself")
        _check_folder(db, name, parent_id, height=len(levels), except_id=folder.id)
        folder.name, folder.parent_id = name, parent_id
        db.commit()
    after = _folder_entry(db, folder)
    if before != after:
        record_change(db, "document_folder", "update", before=before, after=after)
    return folder


def delete_folder(db: Session, folder: DocumentFolder) -> dict[str, int]:
    """Delete the folder with all folders and files in it, also those on hold."""
    with _lock:
        entry = _folder_entry(db, folder)
        ids = [folder_id for level in _below(list_folders(db), folder.id) for folder_id in level]
        files = [file for file in db.query(DocumentFile).all() if file.folder_id in set(ids)]
        listed = [(file.id, _file_entry(db, file), None) for file in files]
        stored = [_file_path(file, state) for file in files for state in (HELD, READY)]
        for file in files:
            db.delete(file)
        db.flush()
        db.delete(folder)  # the database deletes the folders below
        db.commit()
        db.expire_all()
        _unlink(stored)
    entry |= {"folder_count": len(ids) - 1, "file_count": len(files)}
    record_change(db, "document_folder", "delete", before=entry)
    if listed:
        record_changes(db, "document", "delete", listed)
    return {"folders": len(ids) - 1, "files": len(files)}


def _folder_entry(db: Session, folder: DocumentFolder) -> dict:
    return {"id": folder.id, "name": folder.name, "folder": _place(db, folder.parent_id)}


# ── Files ─────────────────────────────────────────────
def list_files(db: Session) -> list[DocumentFile]:
    return (db.query(DocumentFile).filter(DocumentFile.status == READY)
            .order_by(DocumentFile.name).all())


def list_held(db: Session) -> list[DocumentFile]:
    """Files waiting for the chief's decision. For a chief's eyes only."""
    return (db.query(DocumentFile).filter(DocumentFile.status == HELD)
            .order_by(DocumentFile.created_at).all())


def get_file(db: Session, file_id: str, held: bool = False) -> DocumentFile:
    """404 for a file on hold, unless the caller asks for those too."""
    file = db.get(DocumentFile, file_id)
    if file is None or (file.status != READY and not held):
        raise HTTPException(status_code=404, detail="This file does not exist any more")
    return file


def _file_path(file: DocumentFile, status: str | None = None) -> Path:
    name = file.stored_name
    if not _STORED.fullmatch(name):  # a damaged or edited database
        raise HTTPException(status_code=404, detail="This file does not exist any more")
    return storage.documents_dir() / (f"{name}.held" if (status or file.status) == HELD else name)


def content_path(file: DocumentFile) -> Path:
    path = _file_path(file)
    if path.is_symlink() or not path.is_file():
        raise HTTPException(status_code=404, detail="The content of this file is missing on the server")
    return path


def _unlink(paths: list[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.exception("a deleted document is still on the disk: %s", path.name)


def _file_entry(db: Session, file: DocumentFile) -> dict:
    """What the change log keeps about a file."""
    detail = json.loads(file.check_detail)
    entry = {
        "id": file.id,
        "name": name_for_log(file.name),
        "folder": _place(db, file.folder_id),
        "size_bytes": file.size_bytes,
        "status": file.status,
        "check": file.check_status,
        "found": document_check.kinds(detail["rules"]),
    }
    if from_trainee(file):  # whoever decides about it later is somebody else
        entry["uploaded_by"] = file.uploader_name or file.uploader_role
    return entry


def require_free_place(db: Session) -> None:
    if db.query(DocumentFile).count() >= MAX_FILES:
        raise HTTPException(status_code=409, detail=f"At most {MAX_FILES} files are possible")


# ── Files from trainees ───────────────────────────────
def from_trainee(file: DocumentFile) -> bool:
    return file.uploader_role != CHIEF


def trainee_use(db: Session) -> tuple[int, int]:
    """``(bytes, files)`` of everything trainees uploaded, also what is on hold."""
    return db.query(func.coalesce(func.sum(DocumentFile.size_bytes), 0), func.count()).filter(
        DocumentFile.uploader_role != CHIEF).one()


def reserve_for_trainee(db: Session, part: Path, size: int, limits: upload_limits.Limits) -> None:
    """Refuse, or keep room until :func:`free_reservation`: several uploads at once
    would otherwise each find the same room."""
    with _lock:
        used, files = trainee_use(db)
        if used + sum(_arriving.values()) + size > limits.trainee_bytes:
            raise HTTPException(
                status_code=507,
                detail="The part of the storage that is open to you is full. Ask a chief to "
                       "delete files or to raise the limit")
        if files + len(_arriving) >= MAX_TRAINEE_FILES:
            raise HTTPException(
                status_code=409, detail="There are too many files here. Ask a chief to delete some")
        _arriving[part.name] = size


def free_reservation(part: Path) -> None:
    with _lock:
        _arriving.pop(part.name, None)


def expires_at(file: DocumentFile) -> datetime:
    """When a file on hold is deleted if nobody decides."""
    after = TRAINEE_HELD_FOR if from_trainee(file) else ABANDONED_AFTER
    return file.created_at + timedelta(seconds=after)


def add_file(db: Session, part: Path, *, name: str, folder_id: str | None, size: int,
             is_pdf: bool, check: Check, uploader: Caller = Caller(CHIEF)) -> DocumentFile:
    """Turn a received and checked ``.part`` file into a listed or a held one."""
    rules = tuple(dict.fromkeys((*check.rules, *_name_rules(name))))
    if rules:
        check = Check(FLAGGED, rules, check.notes)
    with _lock:
        get_folder(db, folder_id)  # may have been deleted during the upload
        file = DocumentFile(
            folder_id=folder_id, name=_free_name(name, _file_names(db, folder_id)),
            stored_name=part.stem, size_bytes=size, is_pdf=is_pdf,
            status=HELD if check.status == FLAGGED else READY,
            check_status=check.status, check_detail=check.detail(),
            uploader_role=uploader.role, uploader_name=uploader.name,
        )
        if file.status == HELD and from_trainee(file) and (
                sum(map(from_trainee, list_held(db))) >= MAX_TRAINEE_HELD):
            raise HTTPException(
                status_code=409,
                detail="This file seems to contain patient information, and too many such files "
                       "are waiting for the chief already. It was not kept")
        final = _file_path(file)
        os.replace(part, final)
        try:
            db.add(file)
            db.commit()
        except BaseException:
            db.rollback()
            final.unlink(missing_ok=True)
            raise
    record_change(db, "document", "create", after={**_file_entry(db, file), "acknowledged": True})
    return file


def release_file(db: Session, file: DocumentFile) -> DocumentFile:
    """The chief has seen the warning and wants the file uploaded anyway."""
    with _lock:
        db.refresh(file)
        if file.status == READY:
            return file
        held, ready = _file_path(file, HELD), _file_path(file, READY)
        if not ready.is_file():  # it is there after a restart in the middle of this
            if not held.is_file():
                raise HTTPException(
                    status_code=404, detail="The content of this file is missing on the server")
            os.replace(held, ready)
        before = _file_entry(db, file)
        file.name = _free_name(file.name, _file_names(db, file.folder_id))
        file.status = READY
        db.commit()
    record_change(db, "document", "override", before=before, after=_file_entry(db, file))
    return file


def update_file(db: Session, file: DocumentFile, changes: dict) -> DocumentFile:
    with _lock:
        before = _file_entry(db, file)
        name = clean_name(changes["name"]) if "name" in changes else file.name
        ending = extension_of(file.name)
        if ending and not extension_of(name):  # without it no program opens the file
            name = clean_name(f"{name}.{ending}")
        folder_id = changes.get("folder_id", file.folder_id)
        get_folder(db, folder_id)
        if name.casefold() in _file_names(db, folder_id, except_id=file.id):
            raise HTTPException(status_code=409, detail="A file with this name is already there")
        file.name, file.folder_id = name, folder_id
        db.commit()
    after = _file_entry(db, file)
    if before != after:
        record_change(db, "document", "update", before=before, after=after)
    return file


def delete_file(db: Session, file: DocumentFile, *, by_the_app: bool = False) -> None:
    """Also cancels an upload on hold."""
    with _lock:
        entry = _file_entry(db, file)
        stored = [_file_path(file, HELD), _file_path(file, READY)]
        db.delete(file)
        db.commit()
        _unlink(stored)
    who = {"actor_role": "system", "actor": Caller()} if by_the_app else {}
    record_change(db, "document", "delete", before=entry, **who)


def purge_abandoned(db: Session) -> int:
    """Delete files nobody decided on, and what interrupted uploads left behind."""
    removed = 0
    with _lock:
        now = datetime.utcnow()
        for file in list_held(db):
            if expires_at(file) <= now:
                delete_file(db, file, by_the_app=True)
                removed += 1
        waiting = {file.stored_name for file in list_held(db)}
        folder = storage.documents_dir()
        for path in folder.iterdir() if folder.is_dir() else ():
            if path.is_symlink() or not _HALF.fullmatch(path.name) or path.stem in waiting:
                continue
            try:
                if time.time() - path.stat().st_mtime >= ABANDONED_AFTER:
                    path.unlink()
                    removed += 1
            except FileNotFoundError:
                pass
    return removed
