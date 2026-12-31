"""Small PDFs for the tests: plain pages from services/text_pdf.py, changed with pypdf.

``build`` functions get a :class:`pypdf.PdfWriter`. Places are in points from the
top left corner of an A4 page. pypdf cannot write AES without another package, so
two files with that encryption are in ``files/``.
"""

import io
from pathlib import Path

from pypdf import PdfWriter
from pypdf.annotations import Text
from pypdf.generic import (
    ArrayObject,
    ByteStringObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    NullObject,
    NumberObject,
    StreamObject,
    TextStringObject,
)

from services import text_pdf

FILES = Path(__file__).with_name("files")
_HEIGHT = 842
WHOLE_PAGE = (0, 0, 595, _HEIGHT)


def pdf(*pages: str, build=None, password: str | None = None) -> bytes:
    writer = PdfWriter(clone_from=io.BytesIO(text_pdf.write(*pages)))
    if build:
        build(writer)
    if password is not None:
        writer.encrypt(password, "owner", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def draw(writer, content: bytes, page: int = 0) -> None:
    """Add drawing commands to a page."""
    stream = StreamObject()
    stream.set_data(content)
    target = writer.pages[page]
    before = target.raw_get("/Contents")
    target[NameObject("/Contents")] = ArrayObject(
        [*(before if isinstance(before, ArrayObject) else [before]), writer._add_object(stream)])


def write_at(writer, x: float, y: float, text: str, page: int = 0, sideways: bool = False, size: float = 11) -> None:
    turn = b"0 1 -1 0" if sideways else b"1 0 0 1"
    draw(writer, b"BT /F1 %g Tf %s %g %g Tm (%s) Tj ET" % (size, turn, x, _HEIGHT - y, text.encode("cp1252")), page)


def _picture(box) -> bytes:
    left, top, right, bottom = box
    return b"q %g 0 0 %g %g %g cm BI /W 1 /H 1 /BPC 8 /CS /G ID \x80 EI Q" % (
        right - left, bottom - top, left, _HEIGHT - bottom)


def add_picture(writer, box, page: int = 0) -> None:
    draw(writer, _picture(box), page)


def add_scan(writer) -> None:
    """A page that is one picture, inside two nested drawings as some scanners write it."""
    writer.add_blank_page(595, _HEIGHT)
    inner = _drawing(writer, _picture((0, 0, 100, _HEIGHT)), {})
    outer = _drawing(writer, b"q 5.95 0 0 1 0 0 cm /X Do Q", {"/X": inner})
    page = writer.pages[-1]
    page[NameObject("/Resources")] = _dictionary({"/XObject": _dictionary({"/X": outer})})
    page[NameObject("/Contents")] = _stream(writer, b"/X Do")


def _dictionary(values: dict) -> DictionaryObject:
    return DictionaryObject({NameObject(key): value for key, value in values.items()})


def _stream(writer, data: bytes, values: dict | None = None):
    stream = StreamObject()
    stream.set_data(data)
    stream.update(_dictionary(values or {}))
    return writer._add_object(stream)


def _drawing(writer, content: bytes, drawings: dict):
    return _stream(writer, content, {
        "/Type": NameObject("/XObject"), "/Subtype": NameObject("/Form"),
        "/BBox": ArrayObject(map(FloatObject, WHOLE_PAGE)),
        "/Resources": _dictionary({"/XObject": _dictionary(drawings)})})


def add_comment(writer, text: str) -> None:
    writer.add_annotation(0, Text(rect=(100, 700, 120, 720), text=text))


def add_file_comment(writer) -> None:
    writer.add_annotation(0, _dictionary({
        "/Type": NameObject("/Annot"), "/Subtype": NameObject("/FileAttachment"),
        "/Rect": ArrayObject(map(FloatObject, (100, 700, 120, 720)))}))


def set_xmp(writer, text: str) -> None:
    writer.root_object[NameObject("/Metadata")] = _stream(
        writer, f"<x:xmpmeta>{text}</x:xmpmeta>".encode(),
        {"/Type": NameObject("/Metadata"), "/Subtype": NameObject("/XML")})


def add_field(writer, name: str, value: str, shown: bool = True) -> None:
    """A text field; with ``shown`` false the form has it, but no page does."""
    field = _dictionary({
        "/FT": NameObject("/Tx"), "/T": TextStringObject(name), "/V": TextStringObject(value)})
    if shown:
        field.update(_dictionary({
            "/Type": NameObject("/Annot"), "/Subtype": NameObject("/Widget"),
            "/Rect": ArrayObject(map(FloatObject, (100, 700, 300, 720)))}))
        field = writer.add_annotation(0, field)
    _set_form(writer, field.indirect_reference if shown else writer._add_object(field))


def add_inherited_field(writer, name: str, value: str) -> None:
    """The field on the page is empty; its name and value are those of its parent."""
    parent = _dictionary({"/FT": NameObject("/Tx"), "/T": TextStringObject(name), "/V": TextStringObject(value)})
    reference = writer._add_object(parent)
    child = writer.add_annotation(0, _dictionary({
        "/Type": NameObject("/Annot"), "/Subtype": NameObject("/Widget"), "/Parent": reference,
        "/T": NullObject(), "/V": NullObject(),
        "/Rect": ArrayObject(map(FloatObject, (100, 700, 300, 720)))}))
    parent[NameObject("/Kids")] = ArrayObject([child.indirect_reference])
    _set_form(writer, reference)


def add_loose_field(writer, name: str, value: str) -> None:
    """A field on the page of a document without a form, as merging files leaves it."""
    parent = _dictionary({"/FT": NameObject("/Tx"), "/T": TextStringObject(name)})
    writer.add_annotation(0, _dictionary({
        "/Type": NameObject("/Annot"), "/Subtype": NameObject("/Widget"), "/Parent": writer._add_object(parent),
        "/V": TextStringObject(value), "/Rect": ArrayObject(map(FloatObject, (100, 700, 300, 720)))}))


def set_broken_title(writer) -> None:
    """Half of a surrogate pair, as programs leave it that cut a title within an emoji."""
    writer.add_metadata({"/Title": "x"})
    writer._info.get_object()[NameObject("/Title")] = ByteStringObject(b"\xfe\xff\x00A\xd8\x3d")


def use_unnamed_letters(writer) -> None:
    """Every letter becomes a drawing, and the font does not say which letter it is."""
    codes = range(32, 127)
    shape = _stream(writer, b"600 0 0 0 500 700 d1 0 0 500 700 re f")
    names = [NameObject(f"/g{code}") for code in codes]
    writer.pages[0]["/Resources"]["/Font"]["/F1"].update(_dictionary({
        "/Subtype": NameObject("/Type3"), "/FirstChar": NumberObject(32), "/LastChar": NumberObject(126),
        "/Widths": ArrayObject([NumberObject(600)] * len(codes)),
        "/FontBBox": ArrayObject(map(NumberObject, (0, 0, 1, 1))),
        "/FontMatrix": ArrayObject(map(FloatObject, (0.001, 0, 0, 0.001, 0, 0))),
        "/CharProcs": DictionaryObject(dict.fromkeys(names, shape)),
        "/Encoding": _dictionary({"/Differences": ArrayObject([NumberObject(32), *names])})}))


def _set_form(writer, field) -> None:
    writer.root_object[NameObject("/AcroForm")] = _dictionary({"/Fields": ArrayObject([field])})
