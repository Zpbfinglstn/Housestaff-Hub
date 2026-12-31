"""Consistent online backup and guarded restore (spec: phase 7).

``create_backup`` may run while the app is serving: the database is copied
through SQLite's online backup API and bundled with the uploaded PDFs and the
shared documents into one mode-0600 ``.tar.gz``. The session signing key is left
out on purpose: whoever found a lost backup could sign their own chief session
with it, even after the passwords were changed. Documents that wait for the
chief's decision are left out too: they may hold patient information.

``restore_backup`` must run with the app stopped. It unpacks into a private
staging directory, checks everything there, and only then moves the restored
files into place. Whatever they replace is kept in ``pre-restore-<UTC>/``. The
app generates a new signing key on its next start, so everyone signs in again.
"""

import gzip
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
import time
import zlib
from contextlib import closing
from pathlib import Path
from typing import BinaryIO

from services import storage

BACKUP_PREFIX = "housestaff-hub-backup-"

DATABASE = "app.db"
_KEY = "secret_key"
_UPLOADS = storage.LIBRARY
_DOCUMENTS = storage.DOCUMENTS  # not in backups made before there were documents
# The only member names a backup may contain. No leading dot, no separators.
_FILE_MEMBER = re.compile(r"uploads/[A-Za-z0-9_][A-Za-z0-9_.-]*|documents/[0-9a-f]{32}")
# Sidecar files belong to one exact database file; a leftover would corrupt a restored one.
_REPLACED = (DATABASE, f"{DATABASE}-journal", f"{DATABASE}-wal", f"{DATABASE}-shm", _KEY,
             _UPLOADS, _DOCUMENTS)


class BackupError(RuntimeError):
    """A backup or restore was refused, or could not be completed."""


def _stamp() -> str:
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def configured_data_dir() -> Path:
    """DATA_DIR, provided the database and uploads really live there."""
    from config import settings

    data_dir = storage.data_dir()
    if settings.DATABASE_URL != f"sqlite:///{os.path.join(settings.DATA_DIR, DATABASE)}":
        raise BackupError("DATABASE_URL is overridden; back that database up with its own tools")
    if storage.library_dir().resolve() != (data_dir / _UPLOADS).resolve():
        raise BackupError("UPLOAD_DIR is outside DATA_DIR; this command only covers DATA_DIR")
    return data_dir


# ── Backup ────────────────────────────────────────────
def _database(data_dir: Path) -> Path:
    database = data_dir / DATABASE
    if not database.is_file():
        raise BackupError(f"no database at {database}")
    return database


def database_size(data_dir: Path) -> int:
    return _database(data_dir).stat().st_size


def copy_database(data_dir: Path, target: Path) -> None:
    """A consistent copy, also while the app is writing."""
    with closing(sqlite3.connect(_database(data_dir))) as source, (
            closing(sqlite3.connect(target))) as copy:
        source.backup(copy)


def file_name() -> str:
    return f"{BACKUP_PREFIX}{_stamp()}.tar.gz"


def size_of(data_dir: Path) -> int:
    """About how large a backup is; files that are deleted meanwhile do not matter."""
    total = database_size(data_dir)
    for path, _ in stored_files(data_dir):
        try:
            total += path.stat().st_size
        except FileNotFoundError:
            pass
    return total


def create_backup(data_dir: Path | str, out_dir: Path | str | None = None) -> Path:
    """Write a timestamped archive and return its path."""
    data_dir = Path(data_dir)
    out_dir = Path(out_dir) if out_dir is not None else data_dir / "backups"
    _database(data_dir)

    out_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Work next to the destination (mkdtemp is 0700): /tmp may be a small tmpfs,
    # and a half-written archive must never carry a final name.
    with tempfile.TemporaryDirectory(dir=out_dir, prefix=".partial-") as scratch:
        snapshot = Path(scratch) / DATABASE
        copy_database(data_dir, snapshot)
        partial = Path(scratch) / "archive"
        handle = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(handle, "wb") as raw:
            with tarfile.open(fileobj=raw, mode="w:gz") as tar:
                tar.add(snapshot, arcname=DATABASE)
                _add_uploads(tar, data_dir / _UPLOADS)
                _add_uploads(tar, data_dir / _DOCUMENTS)
            raw.flush()
            os.fsync(raw.fileno())
        return _publish(partial, out_dir)


def _add_uploads(tar: tarfile.TarFile, uploads: Path) -> None:
    add_files(tar, _files_in(uploads))


def _files_in(uploads: Path) -> list[tuple[Path, str]]:
    """What belongs in a backup: the files, and their names in the archive."""
    files = []
    for path in sorted(uploads.glob("*")) if uploads.is_dir() else []:
        member = f"{uploads.name}/{path.name}"
        # ".part" files are uploads still being received. ".held" documents do not
        # match either: the chief has not accepted them yet.
        if path.is_symlink() or path.suffix == ".part" or not _FILE_MEMBER.fullmatch(member):
            continue
        if path.is_file():
            files.append((path, member))
    return files


def stored_files(data_dir: Path) -> list[tuple[Path, str]]:
    return _files_in(data_dir / _UPLOADS) + _files_in(data_dir / _DOCUMENTS)


def add_files(tar: tarfile.TarFile, files: list[tuple[Path, str]]) -> None:
    for path, member in files:
        try:
            tar.add(path, arcname=member)
        except FileNotFoundError:  # deleted in the app since the list was made
            continue


def _publish(partial: Path, out_dir: Path) -> Path:
    """Give the finished archive a unique name without overwriting another."""
    stamp = _stamp()
    for attempt in range(100):
        suffix = f"-{attempt}" if attempt else ""
        final = out_dir / f"{BACKUP_PREFIX}{stamp}{suffix}.tar.gz"
        try:
            os.link(partial, final)
            return final
        except FileExistsError:
            continue
    raise BackupError("cannot create a unique backup file name")


# ── Restore ───────────────────────────────────────────
def restore_backup(archive: Path | str | BinaryIO, data_dir: Path | str) -> Path | None:
    """Replace the contents of ``data_dir`` with a backup (app stopped).

    ``archive`` is a path or a binary stream. Returns the directory holding the
    replaced files, or ``None`` when there was nothing to replace. On any
    error before the final move, ``data_dir`` is left as it was.
    """
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=data_dir, prefix=".restore-") as scratch:
        staged = Path(scratch) / "data"
        staged.mkdir(mode=0o700)
        try:
            if isinstance(archive, (str, Path)):
                with open(archive, "rb") as stream:
                    _unpack(stream, staged)
            else:
                _unpack(archive, staged)
        except (tarfile.TarError, EOFError, OSError, zlib.error) as error:
            raise BackupError(f"cannot read the archive: {error}") from error
        _check_database(staged / DATABASE)
        _end_sessions(staged / DATABASE)
        (staged / _UPLOADS).mkdir(mode=0o700, exist_ok=True)
        return _swap_in(staged, data_dir)


def _unpack(stream: BinaryIO, target: Path) -> None:
    """Copy out allowlisted regular files; refuse the archive on anything else."""
    seen = set()
    with gzip.GzipFile(fileobj=stream) as unzipped:
        _unpack_members(unzipped, target, seen)
        # tarfile stops at the end marker. Read on to the end of the gzip data,
        # whose length and checksum expose a truncated or damaged archive.
        while unzipped.read(1024 * 1024):
            pass
    if DATABASE not in seen:
        raise BackupError(f"the archive does not contain {DATABASE}")


def _unpack_members(unzipped: BinaryIO, target: Path, seen: set[str]) -> None:
    with tarfile.open(fileobj=unzipped, mode="r|") as tar:
        for member in tar:
            name = member.name
            if name != DATABASE and not _FILE_MEMBER.fullmatch(name):
                raise BackupError(f"refusing archive with unexpected member {name!r}")
            if not member.isreg():
                raise BackupError(f"refusing archive: {name!r} is not a regular file")
            if name in seen:
                raise BackupError(f"refusing archive with duplicate member {name!r}")
            seen.add(name)
            # Written by hand, not extracted: owner, mode and links in the archive are ignored.
            path = target / name
            path.parent.mkdir(mode=0o700, exist_ok=True)
            handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(handle, "wb") as out:
                shutil.copyfileobj(tar.extractfile(member), out)


def _check_database(path: Path) -> None:
    try:
        with closing(sqlite3.connect(path)) as db:
            result = db.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.DatabaseError as error:
        raise BackupError(f"the archived database is damaged: {error}") from error
    if result != "ok":
        raise BackupError("the archived database fails SQLite's integrity check")
    if "auth_credentials" not in tables:
        raise BackupError("the archived database is not a Housestaff Hub database")


def _end_sessions(path: Path) -> None:
    """Raise the session versions above any that were ever handed out.

    The backup may predate a password change; its older version numbers would
    make the sessions ended by that change valid again when SECRET_KEY is set
    in the environment and so survives the restore. One-time codes in it may have
    been used since, so they stop working too.
    """
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE auth_credentials SET token_version = ?", (int(time.time()),))
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accounts'").fetchone():
            db.execute("UPDATE accounts SET token_version = ?, invite_hash = NULL, "
                       "invite_expires_at = NULL", (int(time.time()),))
        db.commit()


def _swap_in(staged: Path, data_dir: Path) -> Path | None:
    replaced = None
    existing = [name for name in _REPLACED if os.path.lexists(data_dir / name)]
    if existing:
        replaced = Path(tempfile.mkdtemp(dir=data_dir, prefix=f"pre-restore-{_stamp()}-"))
        for name in existing:
            os.replace(data_dir / name, replaced / name)
    for path in list(staged.iterdir()):
        os.replace(path, data_dir / path.name)
    return replaced
