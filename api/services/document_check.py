"""Looks for patient identifiers in an uploaded document, whatever its type.

The answer informs the chief and never refuses a file: ``flagged`` files wait
for a decision, and what could not be read is reported as such, not as clean.

Like PDFs (services/pdf_worker.py) the file is read in a separate process with
limits on memory and time and none of the app's environment. That process is
``python -m services.document_check <file> <extension>``; services/document_text.py
does the reading. It prints one JSON line per discovery, so what it found
before it was stopped still counts.
"""

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from services import pdf_worker, phi_guard

_API_DIR = Path(__file__).resolve().parents[1]
_MEMORY_BYTES = 768 * 1024 * 1024
# document_text.py stops by itself before this, and then says how far it got.
_CPU_SECONDS = 25
# Together below the 60 seconds after which many proxies give up on a request.
_WALL_SECONDS = 30
_WAIT_SECONDS = 20

CLEAR = "clear"  # all text was read and nothing found
PARTIAL = "partial"  # nothing found, but some of it could not be read
UNCHECKED = "unchecked"  # nothing could be read
FLAGGED = "flagged"

# Why something was not checked; the ids are what the database keeps.
NOTES = {
    "archive": "it is an archive, and the files inside it cannot be checked",
    "attachments": "it has other files inside, which were not checked",
    "damaged": "it could not be opened completely; it may be damaged",
    "dicom": "it is a medical image (DICOM), which normally carries the patient's name",
    "encrypted": "it is protected by a password",
    "image": "pictures cannot be read",
    "no_text": "it has no text that can be read",
    "old_office": "it is in an old Office format that can only be searched roughly",
    "pictures": "it contains pictures, which were not checked",
    "scan": "it has scanned pages, which cannot be read",
    "stopped": "it is damaged or too complex to read",
    "too_large": "it is too large to check completely",
    "unknown": "this type of file cannot be read",
}


class CheckerBusy(RuntimeError):
    """Too many files are being read right now."""


@dataclass(frozen=True)
class Check:
    status: str
    rules: tuple[str, ...] = ()  # phi_guard rule ids
    notes: tuple[str, ...] = ()  # keys of NOTES

    def detail(self) -> str:
        return json.dumps({"rules": self.rules, "notes": self.notes})


def kinds(rules) -> list[str]:
    """ "medical record number (MRN)": what was found, never the text itself."""
    return [phi_guard.describe(rule) for rule in rules]


def check_file(path: Path, extension: str) -> Check:
    """Read a stored file. ``extension`` is only a hint for plain text formats."""
    if not pdf_worker._slots.acquire(timeout=_WAIT_SECONDS):
        raise CheckerBusy
    try:
        done = subprocess.run(
            [sys.executable, "-m", "services.document_check", str(Path(path).resolve()), extension],
            cwd=_API_DIR,
            env={"PYTHONDONTWRITEBYTECODE": "1"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=_WALL_SECONDS,
        )
        output = done.stdout
    except subprocess.TimeoutExpired as stopped:
        output = stopped.stdout or b""
    finally:
        pdf_worker._slots.release()
    return _judge(output)


def _judge(output: bytes) -> Check:
    rules, notes, read, finished = [], [], False, False
    for line in output.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:  # cut off in the middle
            continue
        if not isinstance(entry, dict):
            continue
        if entry.get("rule") in phi_guard.RULE_IDS:
            rules.append(entry["rule"])
        elif entry.get("note") in NOTES:
            notes.append(entry["note"])
        read = read or "read" in entry
        finished = finished or "done" in entry
    if not finished:
        notes.append("stopped")
    elif not read and not notes:
        notes.append("no_text")
    status = FLAGGED if rules else UNCHECKED if not read else PARTIAL if notes else CLEAR
    return Check(status, tuple(dict.fromkeys(rules)), tuple(dict.fromkeys(notes)))


# ── Inside the worker ─────────────────────────────────
def _main() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (_MEMORY_BYTES, _MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (_CPU_SECONDS, _CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))  # it has nothing to write
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    from services import document_text

    def emit(entry: dict) -> None:
        # stdout is a pipe, which RLIMIT_FSIZE does not limit.
        sys.stdout.write(json.dumps(entry) + "\n")
        sys.stdout.flush()

    path, extension = sys.argv[1:]
    document_text.read(Path(path), extension, emit)
    emit({"done": True})
    os._exit(0)


if __name__ == "__main__":
    _main()
