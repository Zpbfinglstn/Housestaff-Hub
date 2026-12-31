"""Where files are kept. Every other module asks here.

Everything lives below :func:`data_dir`: the database, the keys, the library's
PDFs and the shared documents. For a request that belongs to a demo
(services/demo.py) that is a folder of the demo's own.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from config import settings

LIBRARY = "uploads"
DOCUMENTS = "documents"

# Set by the access policy for one request. A thread started for that request gets
# a copy; everything else (startup, the daily work) never has one.
_demo: ContextVar[str | None] = ContextVar("demo", default=None)


def demo_id() -> str | None:
    """The demo this code runs for; None for the real data."""
    return _demo.get()


@contextmanager
def use_demo(demo_id: str | None) -> Iterator[None]:
    token = _demo.set(demo_id)
    try:
        yield
    finally:
        _demo.reset(token)


def demos_dir() -> Path:
    return Path(settings.DATA_DIR) / "demo"


def data_dir() -> Path:
    demo = _demo.get()
    return demos_dir() / demo if demo else Path(settings.DATA_DIR)


def library_dir() -> Path:
    """Uploaded PDFs of articles."""
    if not _demo.get() and settings.UPLOAD_DIR != os.path.join(settings.DATA_DIR, LIBRARY):
        return Path(settings.UPLOAD_DIR)  # moved by the environment
    return data_dir() / LIBRARY


def documents_dir() -> Path:
    """The files of the Documents page, under random names."""
    return data_dir() / DOCUMENTS


def make_dirs() -> None:
    for path in (data_dir(), library_dir(), documents_dir()):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
