"""Small Office files for the document tests, as the real programs structure them."""

import io
import zipfile
from xml.sax.saxutils import escape

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
ODF = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
       'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
       'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"')


def zipped(parts: dict[str, str | bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return out.getvalue()


def _paragraph(text: str) -> str:
    """One word per run, as Word writes text that was edited or spell-checked."""
    runs = "".join(
        f'<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">{escape(piece)}</w:t></w:r>'
        for piece in (text[:2], text[2:]))
    return f"<w:p>{runs}</w:p>"


def docx(*paragraphs: str, rows=(), extra: dict | None = None) -> bytes:
    table = "".join(
        "<w:tr>" + "".join(f"<w:tc>{_paragraph(cell)}</w:tc>" for cell in row) + "</w:tr>" for row in rows)
    body = "".join(map(_paragraph, paragraphs)) + (f"<w:tbl>{table}</w:tbl>" if table else "")
    return zipped({
        "[Content_Types].xml": "<Types/>",
        "word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>",
        **(extra or {}),
    })


def xlsx(rows, extra: dict | None = None) -> bytes:
    """Texts as shared strings, numbers as numbers."""
    shared: list[str] = []

    def cell(reference: str, value) -> str:
        if isinstance(value, str):
            shared.append(value)
            return f'<c r="{reference}" t="s"><v>{len(shared) - 1}</v></c>'
        return f'<c r="{reference}"><v>{value}</v></c>'

    data = "".join(
        f'<row r="{number}">'
        + "".join(cell(f"{chr(65 + column)}{number}", value) for column, value in enumerate(row)
                  if value is not None)
        + "</row>"
        for number, row in enumerate(rows, start=1))
    strings = "".join(f"<si><t>{escape(text)}</t></si>" for text in shared)
    return zipped({
        "[Content_Types].xml": "<Types/>",
        "xl/workbook.xml": f'<workbook {S}><sheets><sheet name="Sheet1" sheetId="1"/></sheets></workbook>',
        "xl/sharedStrings.xml": f"<sst {S}>{strings}</sst>",
        "xl/worksheets/sheet1.xml": f"<worksheet {S}><sheetData>{data}</sheetData></worksheet>",
        **(extra or {}),
    })


def pptx(*paragraphs: str, notes: str = "") -> bytes:
    def slide(texts):
        body = "".join(f"<a:p><a:r><a:t>{escape(text)}</a:t></a:r></a:p>" for text in texts)
        return f"<x {A}>{body}</x>"

    return zipped({
        "[Content_Types].xml": "<Types/>",
        "ppt/slides/slide1.xml": slide(paragraphs),
        "ppt/notesSlides/notesSlide1.xml": slide([notes]),
    })


def odt(*paragraphs: str, rows=(), extra: dict | None = None) -> bytes:
    text = "".join(f"<text:p>{escape(paragraph)}</text:p>" for paragraph in paragraphs)
    table = "".join(
        "<table:table-row>" + "".join(
            f"<table:table-cell><text:p>{escape(cell)}</text:p></table:table-cell>" for cell in row)
        + "</table:table-row>" for row in rows)
    return zipped({
        "mimetype": "application/vnd.oasis.opendocument.text",
        "content.xml": f"<office:document-content {ODF}>{text}<table:table>{table}</table:table>"
                       "</office:document-content>",
        **(extra or {}),
    })
