"""What the app wants to know about a PDF, asked of PDFium (through pypdfium2).

Import this only in the limited processes that services/pdf_worker.py and
services/document_check.py start. PDFium is C++ code reading untrusted files, and
it must never be called from two threads at once: those processes have one thread
each, the app itself has many.

PDFium cannot hand out a document's XMP metadata and misses some values of form
fields; pypdf reads those.
"""

import ctypes
import io
import math
import re
from collections import Counter
from collections.abc import Iterator
from functools import cached_property
from pathlib import Path
from statistics import median
from typing import NamedTuple

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

# How PDFium writes a hyphen at the end of a line when the word goes on in the next.
_LINE_HYPHEN = "\ufffe"
_UNKNOWN = "\ufffd"
_LINE = re.compile(rf"[^\r\n{_LINE_HYPHEN}]+{_LINE_HYPHEN}?")
_ODD = re.compile(rf"[\x00-\x08\x0b\x0c\x0e-\x1f{_UNKNOWN}]")
_MAX_NESTING = 30
# pypdf reads a copy that PDFium repaired. Of a larger file it reads the original,
# because the copy would not fit into the memory of the process.
_MAX_COPY = 100 * 1024 * 1024
# What the rules of phi_guard.py need to find as words of their own.
_LABEL = re.compile(
    r"(?i)m\W?r\W?n|medical|records?|mr\s?#|d\.?\s?o\.?\s?b|date|birth|born|ssn|patient|name|chart"
    r"|hospital|account|acct|encounter|pt(?=\W|name|no|num|id)|(?:no|num|number|id|is|was)(?=[a-z]?\d)"
    r"|\d{3}-\d\d-\d{4}")
_JOINED = re.compile(r"[\w-]\w")


class Locked(Exception):
    """The PDF needs a password."""


class Box(NamedTuple):
    """Text with its place; ``top`` is smaller than ``bottom``."""

    left: float
    top: float
    right: float
    bottom: float
    text: str


class Block(NamedTuple):
    text: str
    size: float  # height of its letters


def _wide_string(call, *args) -> str:
    """The UTF-16 result of a PDFium function that fills a buffer.

    pypdfium2's own functions raise an error if half a character is in it.
    """
    size = call(*args, None, 0)
    if size <= 2:
        return ""
    buffer = ctypes.create_string_buffer(size)
    call(*args, ctypes.cast(buffer, ctypes.POINTER(pdfium_c.FPDF_WCHAR)), size)
    return buffer.raw[: size - 2].decode("utf-16-le", "replace")


def _lines(chars: str) -> str:
    return chars.replace("\r\n", "\n").replace(_LINE_HYPHEN, "-\n")


class Pdf:
    """An open document. Raises :class:`Locked`, or ``PdfiumError`` if it is damaged."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._loose_fields = False
        try:
            self._doc = pdfium.PdfDocument(path)
        except pdfium.PdfiumError as error:
            if error.err_code == pdfium_c.FPDF_ERR_PASSWORD:
                raise Locked from None
            raise
        self._doc.init_forms()

    def __enter__(self) -> "Pdf":
        return self

    def __exit__(self, *_) -> None:
        self._doc.close()

    def __len__(self) -> int:
        return len(self._doc)

    def page(self, number: int) -> "Page":
        page = Page(self._doc, number)
        self._loose_fields = self._loose_fields or page.has_loose_fields
        return page

    def _property(self, key: str) -> str:
        return _wide_string(pdfium_c.FPDF_GetMetaText, self._doc, key.encode())

    @property
    def title(self) -> str:
        return self._property("Title").strip()

    def _bookmarks(self) -> Iterator[str]:
        """However deep they are, and also if they lead round in a circle."""
        waiting, seen = [pdfium_c.FPDFBookmark_GetFirstChild(self._doc, None)], set()
        while waiting:
            bookmark = waiting.pop()
            if not bookmark or (address := ctypes.addressof(bookmark.contents)) in seen:
                continue
            seen.add(address)
            yield _wide_string(pdfium_c.FPDFBookmark_GetTitle, bookmark)
            waiting += [pdfium_c.FPDFBookmark_GetNextSibling(self._doc, bookmark),
                        pdfium_c.FPDFBookmark_GetFirstChild(self._doc, bookmark)]

    def _attachments(self) -> Iterator[tuple[str, str | None]]:
        """Each attached file's name, and its text if that can be checked.

        Publishers leave the settings of Acrobat Distiller in their articles, a
        short plain text; everything else counts as a file nobody can check.
        """
        for index in range(self._doc.count_attachments()):
            attachment = self._doc.get_attachment(index)
            name, text = _wide_string(pdfium_c.FPDFAttachment_GetName, attachment), None
            if name.lower().endswith(".joboptions"):
                try:
                    text = bytes(attachment.get_data() or b"").decode("utf-8")
                except UnicodeDecodeError:
                    pass
            yield name, text

    @property
    def has_attachments(self) -> bool:
        """Files attached to the document; ``Page.has_attachment`` has those on a page."""
        return any(text is None for _, text in self._attachments())

    def properties(self) -> Iterator[str]:
        """Title, author and so on, bookmarks, and what is known of attached files."""
        yield from filter(None, map(self._property, self._doc.METADATA_KEYS))
        yield from self._bookmarks()
        for attachment in self._attachments():
            yield from filter(None, attachment)

    def buried(self) -> list[str]:
        """The XMP metadata, and form fields that no page shows or no form lists.

        Call it after the pages were read. Raises if these, or the list of pages,
        cannot be relied on.
        """
        if self._path.stat().st_size > _MAX_COPY and pdfium_c.FPDF_GetSecurityHandlerRevision(self._doc) < 0:
            with self._path.open("rb") as original:
                return self._buried(original)
        # PDFium's own copy: repaired, and without encryption (some files are
        # encrypted but open without a password). Of the file, because reading
        # pages with form fields changes the open document.
        copy = io.BytesIO()
        with pdfium.PdfDocument(self._path) as untouched:
            untouched.save(copy, flags=pdfium_c.FPDF_REMOVE_SECURITY)
        return self._buried(copy)

    def _buried(self, file) -> list[str]:
        import pypdf

        root = _resolved(pypdf.PdfReader(file).trailer["/Root"])
        pages = [node for node, _ in _tree([root["/Pages"]]) if "/Kids" not in node]
        # A viewer may show more pages than the "/Count" that PDFium goes by.
        if len(pages) != len(self):
            raise ValueError("The document has other pages than it says")
        found = []
        metadata = _resolved(root.get("/Metadata"))
        if hasattr(metadata, "get_data"):
            data = metadata.get_data()
            utf16 = data.startswith((b"\xff\xfe", b"\xfe\xff"))
            found.append(data.decode("utf-16" if utf16 else "utf-8", "replace"))
        form = _resolved(root.get("/AcroForm"))
        fields = [values for _, values in _tree(
            _resolved(form.get("/Fields")) or [] if hasattr(form, "get") else [])]
        if self._loose_fields:
            for page in pages:
                fields += [_with_parents(note) for note in map(_resolved, _resolved(page.get("/Annots")) or [])
                           if hasattr(note, "get") and note.get("/Subtype") == "/Widget"]
        for field in fields:
            found.append(f"{field.get('/TU') or field.get('/T') or ''}: {field.get('/V') or ''}")
        return found


def _resolved(value):
    """What a reference in a PDF points to; None for its "null"."""
    value = value.get_object() if hasattr(value, "get_object") else value
    return None if type(value).__name__ == "NullObject" else value


def _values(node) -> dict:
    """What a form field says itself."""
    return {key: value for key in ("/TU", "/T", "/V") if (value := _resolved(node.get(key))) is not None}


def _with_parents(node) -> dict:
    """What a form field says or inherits."""
    values: dict = {}
    for _ in range(_MAX_NESTING):
        if not hasattr(node, "get"):
            break
        values = _values(node) | values
        node = _resolved(node.get("/Parent"))
    return values


def _tree(nodes) -> Iterator[tuple[dict, dict]]:
    """Every node below ``nodes``, and the values it has or inherits.

    A page can be listed twice and then counts twice; a branch is followed once.
    """
    waiting, seen = [(node, {}) for node in nodes], set()
    while waiting:
        node, inherited = waiting.pop()
        reference = getattr(node, "idnum", None)
        node = _resolved(node)
        if not hasattr(node, "get") or (reference in seen and "/Kids" in node):
            continue
        if reference is not None:
            seen.add(reference)
        values = inherited | _values(node)
        yield node, values
        waiting += [(child, values) for child in _resolved(node.get("/Kids")) or []]


class Page:
    def __init__(self, doc: pdfium.PdfDocument, number: int) -> None:
        self._page = doc[number]
        self.notes: list[str] = []  # comments and form fields
        self.has_attachment = False
        self.has_loose_fields = False  # fields without a form, as some programs leave them
        if pdfium_c.FPDFPage_GetAnnotCount(self._page) > 0:
            self._read_annotations(doc.formenv)
            # Draw comments and filled-in fields into the page, so that their
            # text and pictures are found like everything else on it.
            if pdfium_c.FPDFPage_Flatten(self._page, pdfium_c.FLAT_NORMALDISPLAY) == pdfium_c.FLATTEN_SUCCESS:
                self._page.close()
                self._page = doc[number]
        self._quarter = self._turn_upright()

    def _read_annotations(self, form) -> None:
        for index in range(pdfium_c.FPDFPage_GetAnnotCount(self._page)):
            annotation = pdfium_c.FPDFPage_GetAnnot(self._page, index)
            if not annotation:
                continue
            kind = pdfium_c.FPDFAnnot_GetSubtype(annotation)
            if kind == pdfium_c.FPDF_ANNOT_FILEATTACHMENT:
                self.has_attachment = True
            if kind == pdfium_c.FPDF_ANNOT_WIDGET and form:
                label, name, value = (_wide_string(call, form, annotation) for call in (
                    pdfium_c.FPDFAnnot_GetFormFieldAlternateName, pdfium_c.FPDFAnnot_GetFormFieldName,
                    pdfium_c.FPDFAnnot_GetFormFieldValue))
                self.notes.append(f"{label or name}: {value}")
            else:
                self.has_loose_fields |= kind == pdfium_c.FPDF_ANNOT_WIDGET
                self.notes += filter(None, (
                    _wide_string(pdfium_c.FPDFAnnot_GetStringValue, annotation, key)
                    for key in (b"Contents", b"T", b"Subj", b"NM")))
            pdfium_c.FPDFPage_CloseAnnot(annotation)

    # ── Text ──────────────────────────────────────────
    def _turn_upright(self) -> int:
        """PDFium sorts lines by where they are, so most of the text has to be
        upright: tables are often set sideways, and scanners turn whole pages."""
        self._text = self._page.get_textpage()
        count = self._text.count_chars()
        turns = Counter(
            self._quarter_of(index) for index in range(0, count, max(1, count // 300))
            if self._char(index).isalnum())
        quarter = turns.most_common(1)[0][0] if turns else 0
        upright = (360 - 90 * quarter) % 360
        if turns and self._page.get_rotation() != upright:
            self._page.set_rotation(upright)
            self._text = self._page.get_textpage()
        return quarter

    def _quarter_of(self, index: int) -> int:
        """How far one character is turned, in quarters."""
        return round(pdfium_c.FPDFText_GetCharAngle(self._text, index) / (math.pi / 2)) % 4

    def _char(self, index: int) -> str:
        if pdfium_c.FPDFText_IsHyphen(self._text, index) == 1:
            return _LINE_HYPHEN
        code = pdfium_c.FPDFText_GetUnicode(self._text, index)
        # Half of a surrogate pair is no character: it cannot be stored or sent.
        return chr(code) if 0 < code < 0xD800 or 0xDFFF < code < 0x110000 else _UNKNOWN

    @cached_property
    def _chars(self) -> str:
        """One character for each that PDFium counts, so that positions agree."""
        count = self._text.count_chars()
        chars = self._text.get_text_range() if count else ""
        # Fonts can lack the table that says which letter a shape is. PDFium then
        # guesses, and the guess looks like text; better to say it is unknown.
        broken = pdfium_c.FPDFText_HasUnicodeMapError
        if len(chars) == count and not _ODD.search(chars) and not any(
                broken(self._text, index) == 1 for index in range(0, count, 16)):
            return chars
        return "".join(
            _UNKNOWN if broken(self._text, index) == 1 else self._char(index) for index in range(count))

    @cached_property
    def text(self) -> str:
        return _lines(self._chars)

    @cached_property
    def other_readings(self) -> list[str]:
        """What the text may say as well; only for the check of patient information.

        PDFium's guesses for letters without a meaning are often right. And it can
        join a label to the text beside it, as in "Page 7MRN: ...", although there
        is a gap between them or one of them is turned.
        """
        chars = self._chars
        if _UNKNOWN in chars:
            chars = "".join(map(self._char, range(len(chars))))
        parts, start = [], 0
        for index in sorted({index for match in _LABEL.finditer(chars) for index in match.span()}):
            if 0 < index < len(chars) and _JOINED.match(chars, index - 1) and self._apart(index):
                parts.append(chars[start:index])
                start = index
        apart = " ".join([*parts, chars[start:]])
        return [text for text in dict.fromkeys(map(_lines, (chars, apart))) if text != self.text]

    def _apart(self, index: int) -> bool:
        """Whether a character is set off from the one before it."""
        before, after = (pdfium_c.FPDFText_GetCharAngle(self._text, at) for at in (index - 1, index))
        if abs(math.sin((after - before) / 2)) > 0.1:
            return True
        try:
            quarter = self._quarter_of(index)
            left, right = (self._box(at, at + 1, loose=True, quarter=quarter) for at in (index - 1, index))
        except pdfium.PdfiumError:  # a character without a place
            return False
        size = right.bottom - right.top
        # Other than in one word: a gap, another line, or letters of another size.
        return (not -size < right.left - left.right < 0.1 * size
                or max(abs(right.top - left.top), abs(right.bottom - left.bottom)) > 0.05 * size)

    def _box(self, start: int, end: int, loose: bool = False, quarter: int | None = None) -> Box:
        """Of the characters ``start`` to ``end`` of one line, as if upright."""
        quarter = self._quarter if quarter is None else quarter
        text = self._chars[start:end].replace(_LINE_HYPHEN, "-")
        corners = []
        for index in (start, end - 1):
            left, bottom, right, top = self._text.get_charbox(index, loose)
            corners += [(left, -bottom), (right, -top)]
        x, y = zip(*corners)
        if quarter == 1:
            x, y = y, [-value for value in x]
        elif quarter == 2:
            x, y = [-value for value in x], [-value for value in y]
        elif quarter == 3:
            x, y = [-value for value in y], x
        return Box(min(x), min(y), max(x), max(y), text)

    def cells(self, line: re.Pattern) -> Iterator[list[Box]]:
        """The words of each table cell, or of each sentence, in the lines that match."""
        for match in _LINE.finditer(self._chars):
            if not line.search(match.group()):
                continue
            words = [self._box(match.start() + word.start(), match.start() + word.end())
                     for word in re.finditer(r"\S+", match.group())]
            if not words:
                continue
            height = max(word.bottom - word.top for word in words)
            cell = words[:1]
            for before, word in zip(words, words[1:]):
                if not -height < word.left - before.right < height:
                    yield cell
                    cell = []
                cell.append(word)
            yield cell

    def words(self, wanted) -> Iterator[Box]:
        """The words for which ``wanted(text)`` is true, with their places."""
        for match in re.finditer(rf"[^\s{_LINE_HYPHEN}]+", self._chars):
            if wanted(match.group()):
                yield self._box(*match.span())

    def blocks(self) -> list[Block]:
        """Lines that follow each other closely in letters of the same size.

        Text across the reading direction, such as a stamp in the margin, is left out.
        """
        blocks: list[Block] = []
        last_top = 0.0
        for match in _LINE.finditer(self._chars):
            letters = [match.start() + found.start() for found in re.finditer(r"\S", match.group())]
            # The middle of a few, because the first may be a large initial.
            boxes = [self._box(index, index + 1, loose=True)
                     for index in letters[:: max(1, len(letters) // 15)] if self._quarter_of(index) == self._quarter]
            if not boxes:
                continue
            size = median(box.bottom - box.top for box in boxes)
            top = median(box.top for box in boxes)
            text = match.group().replace(_LINE_HYPHEN, "-")
            if blocks and abs(size - blocks[-1].size) < 0.1 * size and -0.5 * size < top - last_top < 1.7 * size:
                blocks[-1] = Block(f"{blocks[-1].text}\n{text}", blocks[-1].size)
            else:
                blocks.append(Block(text, size))
            last_top = top
        return blocks

    # ── Pictures ──────────────────────────────────────
    @cached_property
    def largest_picture(self) -> float:
        """The part of the page that its largest picture covers, from 0 to 1."""
        left, bottom, right, top = self._page.get_bbox()
        area = (right - left) * (top - bottom)
        if area <= 0:
            return 0.0
        largest = 0.0
        for x, y in self._pictures(self._page, [(1, 0, 0, 1, 0, 0)]):
            width = min(max(x), right) - max(min(x), left)
            height = min(max(y), top) - max(min(y), bottom)
            largest = max(largest, width * height / area if width > 0 and height > 0 else 0.0)
            if largest > 0.99:
                break
        return largest

    def _pictures(self, parent, matrices: list[tuple]) -> Iterator[tuple]:
        """The corners of every picture, also of those in nested drawings."""
        page = parent is self._page
        count = (pdfium_c.FPDFPage_CountObjects if page else pdfium_c.FPDFFormObj_CountObjects)(parent)
        get = pdfium_c.FPDFPage_GetObject if page else pdfium_c.FPDFFormObj_GetObject
        for index in range(count):
            item = get(parent, index)
            kind = pdfium_c.FPDFPageObj_GetType(item)
            if kind not in (pdfium_c.FPDF_PAGEOBJ_IMAGE, pdfium_c.FPDF_PAGEOBJ_FORM):
                continue
            matrix = pdfium_c.FS_MATRIX()
            if not pdfium_c.FPDFPageObj_GetMatrix(item, matrix):
                continue
            inner = [(matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f), *matrices]
            if kind == pdfium_c.FPDF_PAGEOBJ_IMAGE:
                corners = [(0, 0), (1, 0), (0, 1), (1, 1)]
                for a, b, c, d, e, f in inner:
                    corners = [(a * x + c * y + e, b * x + d * y + f) for x, y in corners]
                yield tuple(zip(*corners))
            elif len(matrices) < _MAX_NESTING:
                yield from self._pictures(item, inner)
