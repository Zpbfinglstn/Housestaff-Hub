"""Writes a plain text as a PDF: Helvetica on A4, for the sample files of the demo.

By hand, because it is little code and the app itself must not call PDFium (see
services/pdf_reader.py). Text beyond Western European letters becomes "?".
"""

_PAGE = (595, 842)
_MARGIN = 72
# Width of the characters from space to "~" in Helvetica, in thousandths of the size.
_WIDTHS = (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556,
    556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778,
    722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278,
    278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
)


def _width(text: str, size: float) -> float:
    return sum(_WIDTHS[ord(char) - 32] if " " <= char <= "~" else 600 for char in text) * size / 1000


def _wrapped(text: str, size: float) -> list[str]:
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split(" "):
            longer = f"{line} {word}" if line else word
            if line and _width(longer, size) > _PAGE[0] - 2 * _MARGIN:
                lines.append(line)
                longer = word
            line = longer
        lines.append(line)
    return lines


def _content(lines: list[str], size: float) -> bytes:
    shown = b"".join(
        b"(" + line.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
        + b") Tj T*\n" for line in lines)
    start = b"BT /F1 %g Tf %g TL %d %g Td\n" % (size, size * 1.35, _MARGIN, _PAGE[1] - _MARGIN - size)
    return start + shown + b"ET"


def write(*texts: str, size: float = 12) -> bytes:
    """Each text starts on a new page and goes on to the next one if it is long."""
    fitting = int((_PAGE[1] - 2 * _MARGIN) / (size * 1.35))
    pages = []
    for text in texts:
        lines = _wrapped(text, size)
        pages += [lines[start:start + fitting] for start in range(0, len(lines), fitting)]

    # Objects 1 to 3 are the catalog, the list of pages and the font; then each
    # page and its content.
    numbers = range(4, 4 + 2 * len(pages), 2)
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Count %d/Kids[%s]>>" % (len(pages), b" ".join(b"%d 0 R" % number for number in numbers)),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>",
    ]
    for number, lines in zip(numbers, pages):
        content = _content(lines, size)
        objects += [
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 %d %d]/Resources<</Font<</F1 3 0 R>>>>/Contents %d 0 R>>"
            % (*_PAGE, number + 1),
            b"<</Length %d>>stream\n%s\nendstream" % (len(content), content),
        ]

    file = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    places = []
    for number, body in enumerate(objects, start=1):
        places.append(len(file))
        file += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = len(file)
    file += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    file += b"".join(b"%010d 00000 n \n" % place for place in places)
    file += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, table)
    return bytes(file)
