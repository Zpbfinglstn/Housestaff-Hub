"""Reads one untrusted PDF in a separate, limited process.

A 40 KB file can unpack to gigabytes, and the PDF library (PDFium) is C++ code that
must not run in several threads at once. So the app never opens a PDF itself:
:func:`inspect_pdf` starts ``python -m services.pdf_worker <file>``, which
limits its own memory and CPU time, looks at the whole document for patient
information, and prints a small JSON report; :func:`read_text` gets the text of
a stored PDF the same way. The worker gets none of the app's
environment variables, so it holds no secrets.
"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

_API_DIR = Path(__file__).resolve().parents[1]

MAX_PAGES = 500
_MEMORY_BYTES = 768 * 1024 * 1024
_CPU_SECONDS = 20
_WALL_SECONDS = 40
# Each worker may use the memory above, so only a few may run at a time. Shared
# with services/document_check.py.
_slots = threading.BoundedSemaphore(2)


class PdfRejected(ValueError):
    """The PDF was refused. The message is ours and never quotes the file."""


class PdfUnreadable(PdfRejected):
    """Damaged, not really a PDF, or more than the limits allow."""


class PdfBusy(RuntimeError):
    """Too many PDFs are being read right now."""


def inspect_pdf(path: Path) -> dict:
    """Return ``{title, abstract, doi}`` or raise :class:`PdfRejected`."""
    return _report(path, "title")


def read_text(path: Path, max_chars: int) -> tuple[str, bool]:
    """The first ``max_chars`` characters, and whether there was more.

    The pages read are checked for patient information once more: the rules may
    have become stricter since the upload.
    """
    report = _report(path, "text", str(max_chars))
    return report["text"], report["cut"]


def _report(path: Path, expected: str, *args: str) -> dict:
    if not _slots.acquire(timeout=_WALL_SECONDS):
        raise PdfBusy
    try:
        done = subprocess.run(
            [sys.executable, "-m", "services.pdf_worker", str(Path(path).resolve()), *args],
            cwd=_API_DIR,
            env={"PYTHONDONTWRITEBYTECODE": "1"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=_WALL_SECONDS,
        )
        report = json.loads(done.stdout) if done.returncode == 0 else {}
    except (subprocess.TimeoutExpired, ValueError):
        report = {}
    finally:
        _slots.release()
    if "refused" in report:
        raise PdfRejected(report["refused"])
    if expected not in report:
        raise PdfUnreadable("This PDF could not be read. It may be damaged or too complex")
    return report


# ── Inside the worker ─────────────────────────────────
def _inspect(path: str) -> dict:
    from services import phi_guard
    from services.pdf_extractor import PDFExtractor
    from services.pdf_reader import Locked, Pdf

    attached = PdfRejected("This PDF has other files attached, which cannot be checked")
    try:
        pdf = Pdf(Path(path))
    except Locked:
        raise PdfRejected("Password-protected PDFs cannot be checked for patient information")
    with pdf:
        if len(pdf) > MAX_PAGES:
            raise PdfRejected(f"PDFs may have at most {MAX_PAGES} pages")
        if pdf.has_attachments:
            raise attached
        for number in range(len(pdf)):
            page = pdf.page(number)
            if page.has_attachment:
                raise attached
            phi_guard.check_all([page.text, *page.other_readings, *page.notes], phi_guard.IDENTIFIERS)
            if not page.text.strip() and page.largest_picture > 0.5:
                raise PdfRejected(
                    f"Page {number + 1} is a scanned image, which cannot be checked for patient "
                    "information. Use a version with selectable text"
                )
        # Text a reader may never notice.
        phi_guard.check_all(pdf.properties(), phi_guard.IDENTIFIERS)
        phi_guard.check_all(pdf.buried(), phi_guard.IDENTIFIERS)

        found = {
            "title": (PDFExtractor.extract_title(pdf) or "Untitled")[:1000],
            "abstract": PDFExtractor.extract_abstract(pdf)[:phi_guard.MAX_TEXT],
            "doi": PDFExtractor.extract_doi(pdf),
        }
    phi_guard.check_all(found.values(), phi_guard.IDENTIFIERS)
    return found


def _text(path: str, max_chars: int) -> dict:
    from services import phi_guard
    from services.pdf_reader import Locked, Pdf

    parts, length = [], 0
    try:
        pdf = Pdf(Path(path))
    except Locked:
        raise PdfRejected("This PDF is protected by a password")
    with pdf:
        for number in range(min(len(pdf), MAX_PAGES)):
            if length > max_chars:
                break
            page = pdf.page(number)
            phi_guard.check_all([page.text, *page.other_readings], phi_guard.IDENTIFIERS)
            text = page.text.strip()
            parts.append(text)
            length += len(text) + 1
    whole = "\n".join(filter(None, parts))
    if not whole:
        raise PdfRejected("This PDF has no selectable text")
    return {"text": whole[:max_chars], "cut": len(whole) > max_chars}


def _main() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (_MEMORY_BYTES, _MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (_CPU_SECONDS, _CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))  # it has nothing to write
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    from services.phi_guard import PhiViolation

    try:
        path, *limit = sys.argv[1:]
        report = _text(path, int(limit[0])) if limit else _inspect(path)
    except (PdfRejected, PhiViolation) as error:
        report = {"refused": str(error)}
    # stdout is a pipe, which RLIMIT_FSIZE does not limit.
    sys.stdout.write(json.dumps(report))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    # Under ``-m`` this file is __main__; use the importable copy so that the
    # exception classes raised and caught are the same ones.
    from services import pdf_worker

    pdf_worker._main()
