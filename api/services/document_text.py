"""Reads the text of an untrusted file of any type and tries the PHI rules on it.

Runs only inside the limited process that services/document_check.py starts.
Office files are ZIP archives with XML, which the standard library can read. They
are read as a stream, never as a tree, and a document type definition (the way to
entity expansion) ends the part it is in.

A list of patients is usually a table whose heading says "MRN" once, far from the
numbers. :class:`Table` therefore repeats the heading in front of each cell.
"""

import csv
import html
import re
import time
import zipfile
import zlib
from collections.abc import Callable, Iterable
from functools import lru_cache
from pathlib import Path
from xml.parsers import expat

from services import phi_guard

# Rules run on pieces of this many characters; the overlap keeps an identifier
# that lies across two pieces whole.
_WINDOW = 200_000
_OVERLAP = 500
_MAX_CHARS = 40_000_000
_MAX_PLAIN_BYTES = 20 * 1024 * 1024
_MAX_UNPACKED = 500 * 1024 * 1024
_MAX_MEMBERS = 20_000
_MAX_PAGES = 2_000
# Below the hard limit of the process, so that it can still report.
_SECONDS = 15
# Between texts that do not belong together, so that no rule reaches across.
_GAP = " \u00a6 "


class _TooMuch(Exception):
    """More than the limits allow."""


class _Damaged(Exception):
    pass


class Reader:
    """Collects text, tries the rules on it and reports each discovery once."""

    def __init__(self, emit: Callable[[dict], None]) -> None:
        self._emit = emit
        self._reported: set[tuple[str, str]] = set()
        self._parts: list[str] = []
        self._size = 0
        self._tail = ""
        self._asides: list[str] = []
        self._aside_size = 0
        self._total = 0
        self._unpacked = 0
        self._has_text = False

    def _report(self, key: str, value: str) -> None:
        if (key, value) not in self._reported:
            self._reported.add((key, value))
            self._emit({key: value})

    def note(self, code: str) -> None:
        """Something could not be checked; see ``document_check.NOTES``."""
        self._report("note", code)

    def rule(self, rule_id: str) -> None:
        """An identifier was found. What it says is never passed on."""
        self._report("rule", rule_id)

    def text(self, piece: str) -> None:
        """Text in reading order."""
        if not self._has_text and any(map(str.isalnum, piece)):
            self._has_text = True
            self._emit({"read": True})
        for start in range(0, len(piece), _WINDOW):
            part = piece[start:start + _WINDOW]
            self._parts.append(part)
            self._size += len(part)
            if self._size >= _WINDOW:
                self.flush()

    def again(self, text: str) -> None:
        """Another reading of something that :meth:`text` was given."""
        self.tick()
        self._check(text)

    def aside(self, value: str) -> None:
        """A property, sheet name or comment. A file with nothing else has no text."""
        value = value[:_WINDOW]
        self._asides.append(value)
        self._aside_size += len(value)
        if self._aside_size >= _WINDOW:
            self.flush()

    def tick(self, unpacked: int = 0) -> None:
        self._unpacked += unpacked
        if self._unpacked > _MAX_UNPACKED or time.process_time() > _SECONDS:
            raise _TooMuch

    def flush(self) -> None:
        if self._parts:
            window = self._tail + "".join(self._parts)
            self._total += self._size
            self._parts, self._size = [], 0
            self._tail = window[-_OVERLAP:]
            self._check(window)
        if self._asides:
            joined = _GAP.join(self._asides)
            self._total += self._aside_size
            self._asides, self._aside_size = [], 0
            self._check(joined)
        if self._total > _MAX_CHARS:
            raise _TooMuch
        self.tick()

    def _check(self, text: str) -> None:
        for rule_id in phi_guard.find_all(text, phi_guard.IDENTIFIERS):
            self.rule(rule_id)


# ── Tables ────────────────────────────────────────────
_LABEL_HINT = re.compile(
    r"(?i)m\W?r\W?n|medical|\bmr\s?#|dob|d\.\s?o\.\s?b|birth|ssn|social|patient|\bpt\b"
    r"|chart|hospital|account|acct|encounter")
_DATE = re.compile(r"\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4}")


def _digits(text: str) -> int:
    return sum(map(str.isdigit, text))


@lru_cache(maxsize=4096)
def _label(cell: str) -> str | None:
    """The cell if a number below it would be an identifier, else None."""
    if len(cell) > 60 or not _LABEL_HINT.search(cell) or _digits(cell):
        return None
    if re.search(r"(?i)social\s+security", cell):
        return "SSN"
    found = phi_guard.find_all(f"{cell}: 123456789", phi_guard.IDENTIFIERS)
    return cell if found and not phi_guard.find_all(cell, phi_guard.IDENTIFIERS) else None


@lru_cache(maxsize=256)
def _names_somebody(label: str) -> bool:
    return bool(phi_guard.find_all(f"{label}:", phi_guard.IDENTIFIERS))


class Table:
    """Remembers each column's heading and tries it together with every cell below."""

    def __init__(self, reader: Reader) -> None:
        self._reader = reader
        self._labels: dict[int, str] = {}

    def row(self, cells: Iterable[tuple[int, str]]) -> None:
        for column, cell in cells:
            cell = cell.strip()
            if not cell:
                continue
            if label := _label(cell):
                self._labels[column] = label
            elif label := self._labels.get(column):
                if _digits(cell[:200]) >= 3 or (
                        _names_somebody(label) and sum(map(str.isalpha, cell[:200])) >= 2):
                    self._reader.text(f"{_GAP}{label}: {cell[:200]}{_GAP}")


def _delimited(text: str, delimiter: str, reader: Reader) -> None:
    """Lines of cells: CSV files, and what is left of HTML and RTF tables."""
    if not _LABEL_HINT.search(text):
        return
    table = Table(reader)
    lines = text.splitlines()
    try:
        for row in csv.reader(lines, delimiter=delimiter):
            table.row(enumerate(row))
    except csv.Error:  # an enormous cell, usually after a stray quotation mark
        for line in lines:
            table.row(enumerate(line.split(delimiter)))


# ── Plain text, HTML, RTF ─────────────────────────────
def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        if error.start > len(data) - 4:  # cut off within the last character
            return data[:error.start].decode("utf-8-sig")
        return data.decode("cp1252", "replace")


def _plain(text: str, extension: str, reader: Reader) -> None:
    reader.text(text)
    first = "\n".join(text[:20_000].splitlines()[:20])
    # Commas make columns in a CSV file, but not in a letter.
    delimiter = max(",;\t|" if extension in ("csv", "tsv", "tab") else "\t|", key=first.count)
    if delimiter in first:
        reader.text(_GAP)
        _delimited(text, delimiter, reader)


def _markup(text: str, reader: Reader) -> None:
    """HTML, SVG, XML: once as it is (attributes, comments), once without tags."""
    reader.text(text + _GAP)
    if re.search(r"(?i)<(?:img|image|picture|object|embed)\b|data:image/", text):
        reader.note("pictures")
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(?i)</t[dh] ?>", "\t", text)
    text = re.sub(r"(?i)<(?:br|/p|/div|/li|/tr|/table|/h[1-6])\b[^<>]*>", "\n", text)
    text = html.unescape(re.sub(r"<[^<>]*>", "", text))
    reader.text(text + _GAP)
    _delimited(text, "\t", reader)


_RTF = re.compile(
    r"\\([a-z]{1,32})(-?\d{1,10})?[ ]?|\\'([0-9a-f]{2})|\\([^a-z])|([{}])|[\r\n]+|([^\\{}\r\n]+)", re.I)
_RTF_SKIPPED = {
    "fonttbl", "colortbl", "stylesheet", "pict", "objdata", "datastore", "themedata", "rsidtbl",
    "listtable", "listoverridetable", "latentstyles", "colorschememapping", "xmlnstbl",
}
_RTF_BREAKS = {"par": "\n", "line": "\n", "sect": "\n", "page": "\n", "row": "\n", "cell": "\t", "tab": "\t"}


def _rtf(text: str, reader: Reader) -> None:
    out: list[str] = []
    stack: list[tuple[bool, int]] = []
    hidden, fallback, skip = False, 1, 0  # \\uN is followed by a fallback for old readers
    for match in _RTF.finditer(text):
        word, number, byte, symbol, brace, run = match.groups()
        if brace == "{":
            stack.append((hidden, fallback))
        elif brace == "}":
            hidden, fallback = stack.pop() if stack else (False, 1)
        elif word:
            word = word.lower()
            if word in ("pict", "object"):
                reader.note("pictures" if word == "pict" else "attachments")
            if word in _RTF_SKIPPED:
                hidden = True
            elif word == "uc":
                fallback = min(int(number or 1), 10)
            elif word == "u" and number and not hidden:
                out.append(chr(int(number) & 0xFFFF))
                skip = fallback
            elif word in _RTF_BREAKS and not hidden:
                out.append(_RTF_BREAKS[word])
        elif hidden:
            continue
        elif byte:
            if skip:
                skip -= 1
            else:
                out.append(bytes.fromhex(byte).decode("cp1252", "replace"))
        elif symbol:
            out.append({"~": " ", "_": "-"}.get(symbol, symbol if symbol in "\\{}" else ""))
        elif run:
            out.append(run[skip:])
            skip = 0
    plain = "".join(out).encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    reader.text(plain + _GAP)
    _delimited(plain, "\t", reader)


# ── XML inside Office files ───────────────────────────
# In these namespaces a sentence is spread over many elements; elsewhere every
# element is a value of its own.
_RUNNING_TEXT = ("wordprocessingml", "drawingml", "presentationml", "spreadsheetml", "opendocument",
                 "markup-compatibility", "officeDocument/2006/math", "schemas-microsoft-com")
_ACTIONS = {
    "tbl": "table", "table": "table", "tr": "row", "table-row": "row",
    "tc": "cell", "table-cell": "cell", "covered-table-cell": "cell", "gridSpan": "span",
    "p": "\n", "h": "\n", "tab": " ", "br": " ", "cr": " ", "line-break": " ", "s": " ",
    "noBreakHyphen": "-", "v": _GAP, "pt": _GAP, "si": _GAP, "text": _GAP, "author": _GAP,
    "definedName": _GAP,
}
# Attributes that hold words: sheet names, picture descriptions, link targets, cached values.
_ATTRIBUTES = {"name", "displayName", "title", "descr", "caption", "Target", "href", "v"}


@lru_cache(maxsize=4096)
def _action(element: str) -> str | None:
    namespace, _, local = element.rpartition(" ")
    if not any(part in namespace for part in _RUNNING_TEXT):
        return _GAP
    if local == "table" and "spreadsheetml" in namespace:
        return None  # describes a range of cells
    return _ACTIONS.get(local)


def _number(text: str | None) -> int:
    return min(int(text), 20_000) if text and text.isdecimal() and len(text) < 9 else 1


class _OpenTable:
    def __init__(self, reader: Reader) -> None:
        self.table = Table(reader)
        self.cells: list[tuple[int, str]] = []
        self.column = 0
        self.span = 1
        self.text: list[str] | None = None  # of the open cell


class _Body:
    """Documents, slides, notes, comments, headers, properties."""

    def __init__(self, reader: Reader) -> None:
        self._reader = reader
        self._tables: list[_OpenTable] = []  # innermost last

    def start(self, element: str, attributes: dict[str, str]) -> None:
        action = _action(element)
        table = self._tables[-1] if self._tables else None
        if action == "table":
            if len(self._tables) >= 50:
                raise _Damaged
            self._tables.append(_OpenTable(self._reader))
        elif table and action == "row":
            table.cells, table.column = [], 0
        elif table and action == "cell":
            table.text, table.span = [], 1
        for key, value in attributes.items():
            key = key.rpartition(" ")[2]
            if table and (key in ("gridSpan", "number-columns-repeated")
                          or action == "span" and key == "val"):
                table.span = _number(value)
            elif key in _ATTRIBUTES:
                self._reader.aside(value)

    def end(self, element: str) -> None:
        action = _action(element)
        table = self._tables[-1] if self._tables else None
        if action in ("table", "row", "cell", "span"):
            if table is None:
                return
            if action == "cell" and table.text is not None:
                table.cells.append((table.column, "".join(table.text)))
                table.column += table.span
                table.text = None
            elif action == "row":
                table.table.row(table.cells)
                self._reader.text(" ".join(text for _, text in table.cells) + "\n")
                table.cells = []
            elif action == "table":
                self._tables.pop()
                self.characters("\n")
        elif action:
            self.characters(action)

    def characters(self, data: str) -> None:
        if self._tables and self._tables[-1].text is not None:
            self._tables[-1].text.append(data)
        else:
            self._reader.text(data)

    def close(self) -> None:
        """What a damaged part left open."""
        for table in self._tables:
            self._reader.text(" ".join([text for _, text in table.cells] + (table.text or [])))


class _SharedStrings:
    """The texts of a workbook; its cells only hold their numbers."""

    def __init__(self, reader: Reader) -> None:
        self.strings: list[str] = []
        self._reader = reader
        self._open: list[str] | None = None

    def start(self, element: str, attributes: dict[str, str]) -> None:
        if element.endswith(" si"):
            self._open = []

    def end(self, element: str) -> None:
        if element.endswith(" si") and self._open is not None:
            self.strings.append("".join(self._open))
            self._reader.aside(self.strings[-1])
            self._open = None

    def characters(self, data: str) -> None:
        if self._open is not None:
            self._open.append(data)

    def close(self) -> None:
        pass


class _Sheet:
    def __init__(self, reader: Reader, shared: list[str]) -> None:
        self._reader = reader
        self._shared = shared
        self._table = Table(reader)
        self._cells: list[tuple[int, str]] = []
        self._column = 0
        self._kind: str | None = None
        self._value: list[str] | None = None  # of the open cell
        self._in_value = False

    def start(self, element: str, attributes: dict[str, str]) -> None:
        local = element.rpartition(" ")[2]
        if local == "row":
            self._cells, self._column = [], 0
        elif local == "c":
            column = 0
            for letter in attributes.get("r", "")[:4]:
                if not "A" <= letter <= "Z":
                    break
                column = column * 26 + ord(letter) - 64
            self._column = column or self._column + 1
            self._kind, self._value = attributes.get("t"), []
        elif local in ("v", "t"):
            self._in_value = True

    def end(self, element: str) -> None:
        local = element.rpartition(" ")[2]
        if local in ("v", "t"):
            self._in_value = False
        elif local == "c" and self._value is not None:
            text = "".join(self._value)
            if self._kind == "s":
                index = int(text) if text.isdecimal() and len(text) < 10 else -1
                text = self._shared[index] if 0 <= index < len(self._shared) else ""
            self._cells.append((self._column, text))
            self._value = None
        elif local == "row":
            self._table.row(self._cells)
            self._reader.text(" ".join(text for _, text in self._cells) + "\n")
            self._cells = []

    def characters(self, data: str) -> None:
        if self._in_value and self._value is not None:
            self._value.append(data)
        else:  # formulas, page headers
            self._reader.aside(data)

    def close(self) -> None:
        self._reader.text(" ".join(text for _, text in self._cells))


def _xml(archive: zipfile.ZipFile, member: str, reader: Reader, handler) -> None:
    """Feed one part of the archive to ``handler``. A damaged one is noted and left."""

    def refuse(*_) -> None:
        raise _Damaged

    parser = expat.ParserCreate(namespace_separator=" ")
    parser.buffer_text = True
    parser.StartDoctypeDeclHandler = refuse
    parser.StartElementHandler = handler.start
    parser.EndElementHandler = handler.end
    parser.CharacterDataHandler = handler.characters
    try:
        with archive.open(member) as stream:
            while chunk := stream.read(65536):
                reader.tick(len(chunk))
                parser.Parse(chunk, False)
            parser.Parse(b"", True)
    except (expat.ExpatError, _Damaged, zipfile.BadZipFile, zlib.error, EOFError,
            NotImplementedError, ValueError):
        reader.note("damaged")
        handler.close()
    reader.text(_GAP)


_NO_TEXT_PART = re.compile(
    r"(?:^|/)(?:styles|stylesWithEffects|fontTable|webSettings|calcChain|sharedStrings|tableStyles)\.xml$"
    r"|/theme/")


def _office(archive: zipfile.ZipFile, names: list[str], reader: Reader) -> None:
    """docx, xlsx, pptx and their templates and macro versions."""
    if "xl/workbook.bin" in names:
        reader.note("unknown")  # xlsb: a workbook without XML
    if any("/media/" in name for name in names):
        reader.note("pictures")
    if any("/embeddings/" in name for name in names):
        reader.note("attachments")
    shared = _SharedStrings(reader)
    if "xl/sharedStrings.xml" in names:
        _xml(archive, "xl/sharedStrings.xml", reader, shared)
    for name in names:
        if name.startswith("xl/worksheets/") and name.endswith(".xml"):
            _xml(archive, name, reader, _Sheet(reader, shared.strings))
        elif name.endswith((".xml", ".rels")) and not _NO_TEXT_PART.search(name):
            _xml(archive, name, reader, _Body(reader))


def _open_document(archive: zipfile.ZipFile, names: list[str], reader: Reader) -> None:
    """odt, ods, odp."""
    if "META-INF/manifest.xml" in names:
        with archive.open("META-INF/manifest.xml") as stream:
            if b"encryption-data" in stream.read(1024 * 1024):
                return reader.note("encrypted")
    if any(name.startswith(("Pictures/", "media/")) and not name.endswith("/") for name in names):
        reader.note("pictures")
    for name in names:
        # Page headers of a text document are in styles.xml.
        if name.rpartition("/")[2] in ("content.xml", "styles.xml", "meta.xml"):
            _xml(archive, name, reader, _Body(reader))


def _zip(path: Path, reader: Reader) -> None:
    with zipfile.ZipFile(path) as archive:
        members = archive.infolist()
        if len(members) > _MAX_MEMBERS:
            raise _TooMuch
        names = list(dict.fromkeys(member.filename for member in members))
        if any(member.flag_bits & 1 for member in members):
            reader.note("encrypted")
        elif "[Content_Types].xml" in names and any(
                name.startswith(("word/", "xl/", "ppt/")) for name in names):
            _office(archive, names, reader)
        else:
            kind = b""
            if "mimetype" in names:
                with archive.open("mimetype") as stream:
                    kind = stream.read(200)
            if kind.startswith(b"application/vnd.oasis.opendocument"):
                _open_document(archive, names, reader)
            else:
                reader.note("archive")
                for name in names:
                    reader.aside(name)


# ── PDF ───────────────────────────────────────────────
def _pdf_columns(page, reader: Reader) -> None:
    """Numbers printed below a heading such as "MRN"."""
    headings = []
    for words in page.cells(_LABEL_HINT):
        if len(words) > 8:
            continue  # a sentence
        first, last = words[0], words[-1]
        whole = first._replace(right=last.right, bottom=last.bottom, text=" ".join(w.text for w in words))
        for heading in [whole, *words]:
            if (label := _label(heading.text)) and len(headings) < 30:
                headings.append((heading, label))
    if not headings:
        return
    for word in page.words(lambda text: _digits(text) >= 5 or _DATE.search(text)):
        for heading, label in headings:
            if (word.top >= heading.bottom - 2 and word.left < heading.right + 10
                    and word.right > heading.left - 10):
                reader.text(f"{_GAP}{label}: {word.text[:200]}{_GAP}")


def _pdf(path: Path, reader: Reader) -> None:
    from services.pdf_reader import Locked, Pdf

    try:
        pdf = Pdf(path)
    except Locked:
        return reader.note("encrypted")
    with pdf:
        try:
            if pdf.has_attachments:
                reader.note("attachments")
            for value in pdf.properties():
                reader.aside(value)
        except (_TooMuch, MemoryError):
            raise
        except Exception:  # the pages may be fine
            reader.note("damaged")
        for number in range(len(pdf)):
            if number >= _MAX_PAGES:
                raise _TooMuch
            reader.tick()
            try:
                page = pdf.page(number)
                for value in page.notes:
                    reader.aside(value)
                if page.has_attachment:
                    reader.note("attachments")
                reader.text(page.text + "\n")
                for text in page.other_readings:
                    reader.again(text)
                if page.largest_picture > 0.5 and not page.text.strip():
                    reader.note("scan")
                elif page.largest_picture > 0.05:
                    reader.note("pictures")
                if _LABEL_HINT.search(page.text):
                    _pdf_columns(page, reader)
            except (_TooMuch, MemoryError):
                raise
            except Exception:  # one page PDFium cannot read
                reader.note("damaged")
        for value in pdf.buried():
            reader.aside(value)


# ── Everything else ───────────────────────────────────
def _old_office(path: Path, reader: Reader) -> None:
    """doc, xls, ppt, msg: no reader for these, but their text is often plain inside."""
    with path.open("rb") as stream:
        data = stream.read(_MAX_PLAIN_BYTES)
    if "EncryptedPackage".encode("utf-16-le") in data:
        return reader.note("encrypted")  # a current Office file with a password
    reader.note("old_office")
    for run in re.finditer(rb"(?:[\x09\x0a\x0d\x20-\x7e]\x00){4,}|[\x09\x0a\x0d\x20-\x7e]{4,}", data):
        found = run.group()
        reader.aside(found.replace(b"\x00", b"").decode("ascii"))


def _dicom(path: Path, reader: Reader) -> None:
    reader.note("dicom")
    with path.open("rb") as stream:
        head = stream.read(256 * 1024)
    for tag, rule in ((b"\x10\x00\x10\x00PN", "patient-name-label"), (b"\x10\x00\x20\x00LO", "mrn"),
                      (b"\x10\x00\x30\x00DA", "dob")):
        at = head.find(tag)
        if at >= 0 and head[at + 6:at + 8] not in (b"", b"\x00\x00"):  # its length
            reader.rule(rule)


_IMAGES = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"BM", b"II*\x00", b"MM\x00*", b"\x00\x00\x01\x00")
_ARCHIVES = (b"\x1f\x8b", b"7z\xbc\xaf\x27\x1c", b"Rar!", b"BZh", b"\xfd7zXZ")
_IMAGE_TYPES = {"jpg", "jpeg", "png", "gif", "bmp", "tif", "tiff", "webp", "heic", "heif", "avif", "ico"}
_MARKUP_TYPES = {"html", "htm", "xhtml", "xml", "svg"}


def _dispatch(path: Path, extension: str, reader: Reader) -> None:
    """The content decides, not the name: names are often wrong."""
    with path.open("rb") as stream:
        head = stream.read(8192)
    if b"%PDF-" in head[:1024]:
        return _pdf(path, reader)
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return _zip(path, reader)
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return _old_office(path, reader)
    if head[128:132] == b"DICM":
        return _dicom(path, reader)
    utf16 = head.startswith((b"\xff\xfe", b"\xfe\xff"))
    odd = sum(byte < 9 or 13 < byte < 32 for byte in head)
    if not utf16 and (b"\x00" in head or odd > len(head) / 50):
        image = (head.startswith(_IMAGES) or head[8:12] == b"WEBP" or extension in _IMAGE_TYPES
                 or head[4:12] in (b"ftypheic", b"ftypheif", b"ftypmif1", b"ftypavif"))
        return reader.note(
            "image" if image else "archive" if head.startswith(_ARCHIVES) else "unknown")

    with path.open("rb") as stream:
        data = stream.read(_MAX_PLAIN_BYTES)
        if stream.read(1):
            reader.note("too_large")
    text = _decode(data)
    start = text[:200].lstrip("\ufeff \t\r\n").lower()
    if start.startswith("{\\rtf"):
        _rtf(text, reader)
    elif extension in _MARKUP_TYPES or start.startswith(("<!doctype html", "<html", "<?xml", "<svg")):
        _markup(text, reader)
    else:
        if extension in ("eml", "mbox", "mht", "mhtml"):
            reader.note("attachments")
        _plain(text, extension, reader)


def read(path: Path, extension: str, emit: Callable[[dict], None]) -> None:
    """Emit ``{"rule": id}``, ``{"note": code}`` and ``{"read": true}`` for a file."""
    reader = Reader(emit)
    for step in (lambda: _dispatch(path, extension, reader), reader.flush):
        try:
            step()
        except (_TooMuch, MemoryError):
            reader.note("too_large")
        except Exception:  # hostile or broken; the reason would not help the chief
            reader.note("damaged")
