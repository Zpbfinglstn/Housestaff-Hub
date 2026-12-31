"""How large an upload may be, and how much all of them together.

A chief sets both in Settings. Until then MAX_UPLOAD_MB and MAX_STORAGE_MB from
the environment apply, so installs that used them keep their values. Nothing is
cached: a new limit counts from the next upload.
"""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.orm import Session

from config import settings
from services import storage

MB = 1024 * 1024
# What a chief can set at most, whatever the disk could hold.
FILE_CEILING_MB = 2_000
TOTAL_CEILING_MB = 1_000_000
NO_DISK_SPACE = "The server does not have enough free disk space for this file"
_KEYS = {"file_mb": "max_upload_mb", "total_mb": "max_storage_mb"}


@dataclass(frozen=True)
class Limits:
    file_mb: int
    total_mb: int

    @property
    def file_bytes(self) -> int:
        return self.file_mb * MB

    @property
    def total_bytes(self) -> int:
        return self.total_mb * MB

    @property
    def trainee_bytes(self) -> int:
        """What all documents uploaded by trainees may take: the chief keeps the rest."""
        return self.total_bytes // 2


def current(db: Session) -> Limits:
    from models import AppSetting

    stored = {row.key: row.value for row in
              db.query(AppSetting).filter(AppSetting.key.in_(_KEYS.values()))}

    def value(key: str, default: int, ceiling: int) -> int:
        text = stored.get(key) or ""
        return min(int(text) if text.isdecimal() else default, ceiling)

    return Limits(
        file_mb=value(_KEYS["file_mb"], settings.MAX_UPLOAD_MB, FILE_CEILING_MB),
        total_mb=value(_KEYS["total_mb"], settings.MAX_STORAGE_MB, TOTAL_CEILING_MB),
    )


def save(db: Session, limits: Limits) -> None:
    from models import AppSetting
    from services.audit import record_changes

    before, changes = current(db), []
    for name, key in _KEYS.items():
        row = db.get(AppSetting, key) or AppSetting(
            key=key, category="storage", value_type="integer", is_secret=False)
        old, new = str(getattr(before, name)), str(getattr(limits, name))
        row.value = new
        db.add(row)
        if old != new:
            changes.append((key, {"key": key, "value": old}, {"key": key, "value": new}))
    db.commit()
    if changes:
        record_changes(db, "setting", "update", changes)


# ── What is in use ────────────────────────────────────
def _size(folder: Path) -> int:
    total = 0
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    if entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
                except FileNotFoundError:  # deleted meanwhile
                    pass
    except FileNotFoundError:
        pass
    return total


def usage() -> dict[str, int]:
    return {"library": _size(storage.library_dir()), "documents": _size(storage.documents_dir())}


def disk_free() -> int:
    """Bytes that uploads may still use: a full disk would stop the whole app."""
    free = shutil.disk_usage(storage.data_dir()).free
    return free - settings.MIN_FREE_DISK_MB * MB


def disk_is_low() -> bool:
    return disk_free() < 0


def too_large(limits: Limits) -> HTTPException:
    return HTTPException(
        status_code=413,
        detail=f"The file is larger than {limits.file_mb} MB, the limit a chief can change "
               "in Settings, Storage",
    )


def require_room(limits: Limits, more: int = 0) -> None:
    """507 unless ``more`` bytes fit below the total limit and on the disk."""
    if disk_free() < more:
        raise HTTPException(status_code=507, detail=NO_DISK_SPACE)
    if sum(usage().values()) + max(more, 1) > limits.total_bytes:
        raise HTTPException(
            status_code=507,
            detail="The storage for uploads is full. A chief can delete files or raise "
                   "the limit in Settings, Storage",
        )
