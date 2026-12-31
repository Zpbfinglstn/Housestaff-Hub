"""A backup for the chief's browser that leaves nothing on the server.

The archive is the one ``manage backup`` writes, but it is made while it is sent
and never stored. Only the copy of the database needs a place on the disk, in a
private folder of its own. That folder goes when the download has finished, broke
off, stood still or was never fetched, and at the next start if the app stopped in
between.

First :func:`prepare` makes the copy and a ticket; then the browser fetches the
file with the ticket by itself, so that even a large one goes straight to its disk.
A ticket works once, soon, and for the login that asked. One download at a time.
"""

import logging
import queue
import secrets
import shutil
import tarfile
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path

from services import backup
from services.backup import BackupError

logger = logging.getLogger(__name__)

PREFIX = ".backup-download-"
START_WITHIN = 60
STALLED_AFTER = 10 * 60
_LOOK_EVERY = 20
_BLOCK = 256 * 1024

_lock = threading.Lock()
_current: "Download | None" = None


class Busy(RuntimeError):
    """Another backup is being downloaded."""


class Download:
    def __init__(self, data_dir: Path, owner: tuple) -> None:
        self.ticket = secrets.token_urlsafe(32)
        self.owner = owner
        self.started = False
        self.complete = False  # everything was handed over to be sent
        self.sent = 0
        self._data_dir = data_dir
        self._folder: Path | None = None
        self._stop = threading.Event()
        self._blocks: queue.Queue[bytes | None] = queue.Queue(maxsize=4)
        self._moved = time.monotonic()

    def make_copy(self) -> None:
        self._folder = Path(tempfile.mkdtemp(dir=self._data_dir, prefix=PREFIX))  # mode 0700
        backup.copy_database(self._data_dir, self._folder / backup.DATABASE)
        # Listed now: what is uploaded later is not in the copy of the database.
        self._files = backup.stored_files(self._data_dir)
        self._moved = time.monotonic()
        self._watch()

    def close(self) -> None:
        """End it, whatever state it is in, and delete the copy."""
        global _current
        self._stop.set()
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)
        with _lock:
            if _current is self:
                _current = None

    def _watch(self) -> None:
        if self._stop.is_set():
            return
        if time.monotonic() - self._moved > (STALLED_AFTER if self.started else START_WITHIN):
            self.close()
            return
        timer = threading.Timer(_LOOK_EVERY, self._watch)
        timer.daemon = True
        timer.start()

    # ── Sending ───────────────────────────────────────
    def blocks(self) -> Iterator[bytes]:
        """The archive, piece by piece. Raises when it cannot be completed, so that
        the browser reports a failed download instead of keeping half a file."""
        threading.Thread(target=self._write, daemon=True).start()
        while (block := self._next()) is not None:
            self.sent += len(block)
            yield block
        self.complete = True

    def _next(self) -> bytes | None:
        while not self._stop.is_set():
            try:
                block = self._blocks.get(timeout=1)
            except queue.Empty:
                continue
            self._moved = time.monotonic()
            return block
        raise BackupError("the download was stopped")

    def _write(self) -> None:
        """In a thread of its own: tarfile wants to write, the response to read."""
        try:
            with tarfile.open(fileobj=self, mode="w|gz", bufsize=_BLOCK, compresslevel=6) as tar:
                try:
                    tar.add(self._folder / backup.DATABASE, arcname=backup.DATABASE)
                    backup.add_files(tar, self._files)
                except BaseException:
                    self._stop.set()  # or closing the archive would make it look whole
                    raise
            self._put(None)
        except Exception as error:
            if not isinstance(error, BackupError):
                logger.exception("a backup could not be completed")
            self._stop.set()

    def write(self, block: bytes) -> int:
        """For tarfile."""
        self._put(block)
        return len(block)

    def _put(self, block: bytes | None) -> None:
        while not self._stop.is_set():
            try:
                return self._blocks.put(block, timeout=1)
            except queue.Full:
                continue
        raise BackupError("the download was stopped")


def prepare(data_dir: Path, owner: tuple) -> Download:
    global _current
    download = Download(data_dir, owner)
    with _lock:
        if _current is not None:
            raise Busy
        _current = download
    try:
        download.make_copy()
    except BaseException:
        download.close()
        raise
    return download


def take(ticket: str, owner: tuple) -> Download | None:
    """The prepared download, once, for the login that asked for it."""
    with _lock:
        download = _current
        if download is None or download.started or download.owner != owner or (
                not secrets.compare_digest(download.ticket.encode(), ticket.encode())):
            return None
        download.started = True
        return download


def running() -> bool:
    return _current is not None


def stop() -> None:
    """The app is stopping."""
    if download := _current:
        download.close()


def remove_old(data_dir: Path) -> None:
    """At the start: what a crash or a power cut left behind."""
    for path in data_dir.glob(f"{PREFIX}*"):
        shutil.rmtree(path, ignore_errors=True)
