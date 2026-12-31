"""The patient-information check of uploaded documents, in its real process."""

import io
import json
import time
import zipfile

import pytest
from pypdf.generic import NameObject, NumberObject

import office_files as office
import pdf_files
from helpers import make_pdf
from services import document_check, document_text, pdf_worker, phi_guard
from services.document_check import CLEAR, FLAGGED, PARTIAL, UNCHECKED

MRN = "MRN: 00482913"
PATIENTS = [["Name", "MRN", "Visit"], ["Ada Quill", "00482913", "2026-10-01"]]


@pytest.fixture
def check(tmp_path):
    def run(content: bytes, extension: str = ""):
        path = tmp_path / "stored"
        path.write_bytes(content)
        return document_check.check_file(path, extension)

    return run


def _pdf(build) -> bytes:
    return pdf_files.pdf("Rotation schedule for the first quarter", build=build)


def _pdf_table(doc, sideways=False):
    for y, row in enumerate(PATIENTS):
        for x, cell in enumerate(row):
            place = (120 + 20 * y, 700 - 130 * x) if sideways else (72 + 130 * x, 120 + 20 * y)
            pdf_files.write_at(doc, *place, cell, sideways=sideways)


def _pdf_landscape(doc):
    _pdf_table(doc, sideways=True)
    doc.pages[0].rotate(90)


CSV = "\n".join(",".join(row) for row in PATIENTS)
HTML_TABLE = "<table>" + "".join(
    "<tr>" + "".join(f"<td>\n  {cell}\n</td>" for cell in row) + "</tr>" for row in PATIENTS) + "</table>"
RTF_TABLE = r"{\rtf1\ansi " + "".join(
    r"\trowd " + "".join(rf"{cell}\cell " for cell in row) + r"\row " for row in PATIENTS) + "}"

FOUND = {
    "txt": (f"Rounds\n{MRN}".encode(), "txt"),
    "txt-utf16": (MRN.encode("utf-16"), "txt"),
    "md-table": (b"| Name | MRN |\n| --- | --- |\n| Ada | 00482913 |\n", "md"),
    "csv-column": (CSV.encode(), "csv"),
    "csv-quoted": (b'Name,MRN\n"Quill, Ada",00482913\n', "csv"),
    "csv-stray-quote": (b'Name,MRN\n"Quill Ada,00482913\n' + b"x,y\n" * 50_000, "csv"),
    "html-comment": (f"<html><!-- {MRN} --><p>Hello</p>".encode(), "html"),
    "html-split": (b"<html><p>M<b>R</b>N: <i>0048</i>2913</p>", "html"),
    "html-entities": (b"<html><p>MRN&#58;&nbsp;00482913</p>", "html"),
    "html-table": (HTML_TABLE.encode(), "htm"),
    "rtf": (rb"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\f0 The \b MR\b0 N is \'30\'30482913\par}", "rtf"),
    "rtf-table": (RTF_TABLE.encode(), "rtf"),
    "rtf-unicode": (rb"{\rtf1 M\u82?N 00482913}", "rtf"),
    "docx": (office.docx("Rounds", MRN), "docx"),
    "docx-table": (office.docx(rows=PATIENTS), "docx"),
    "docx-merged": (office.docx("x", extra={"word/document.xml": (
        f"<w:document {office.W}><w:tbl>"
        '<w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr><w:p><w:t>Name</w:t></w:p></w:tc>'
        "<w:tc><w:p><w:t>MRN</w:t></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:p><w:t>Quill</w:t></w:p></w:tc><w:tc><w:p><w:t>Ada</w:t></w:p></w:tc>"
        "<w:tc><w:p><w:t>00482913</w:t></w:p></w:tc></w:tr></w:tbl></w:document>")}), "docx"),
    "docx-header": (office.docx("x", extra={
        "word/header1.xml": f"<w:hdr {office.W}><w:p><w:t>{MRN}</w:t></w:p></w:hdr>"}), "docx"),
    "docx-comment": (office.docx("x", extra={
        "word/comments.xml": f"<w:comments {office.W}><w:p><w:t>{MRN}</w:t></w:p></w:comments>"}), "docx"),
    "docx-title": (office.docx("x", extra={
        "docProps/core.xml": f'<c xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Bo</dc:creator>'
                             f"<dc:title>{MRN}</dc:title></c>"}), "docx"),
    "docx-before-damage": (office.docx("x", extra={
        "word/document.xml": f"<w:document {office.W}><w:p><w:t>{MRN}</w:t></w:p>"}), "docx"),
    "xlsx": (office.xlsx([["MRN", "00482913"]]), "xlsx"),
    "xlsx-column": (office.xlsx([["Patient list"], *PATIENTS]), "xlsx"),
    "xlsx-number": (office.xlsx([["Name", None, "MRN"], ["Ada", None, 482913]]), "xlsx"),
    "xlsx-birth-date": (office.xlsx([["Name", "Date of birth"], ["Ada", 22345]]), "xlsx"),
    "xlsx-social-security": (office.xlsx([["Social Security No."], [123456789]]), "xlsx"),
    "xlsx-sheet-name": (office.xlsx([["x"]], extra={
        "xl/workbook.xml": f'<workbook {office.S}><sheet name="MRN 00482913"/></workbook>'}), "xlsx"),
    "pptx": (office.pptx("Morning report", MRN), "pptx"),
    "pptx-notes": (office.pptx("Morning report", notes=MRN), "pptx"),
    "odt": (office.odt(MRN), "odt"),
    "ods-table": (office.odt(rows=PATIENTS), "ods"),
    "old-doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600 + MRN.encode("utf-16-le") + b"\x00" * 90, "doc"),
    "zip-names": (office.zipped({"MRN 00482913.txt": "x"}), "zip"),
    "dicom": (b"\x00" * 128 + b"DICM" + b"\x10\x00\x20\x00LO\x08\x0000482913", "dcm"),
    "pdf": (make_pdf(MRN), "pdf"),
    "pdf-column": (_pdf(_pdf_table), "pdf"),
    "pdf-column-sideways": (_pdf(lambda doc: _pdf_table(doc, sideways=True)), "pdf"),
    "pdf-column-landscape": (_pdf(_pdf_landscape), "pdf"),
    "pdf-comment": (_pdf(lambda doc: pdf_files.add_comment(doc, MRN)), "pdf"),
    "pdf-field": (_pdf(lambda doc: pdf_files.add_field(doc, "MRN", "00482913")), "pdf"),
    "pdf-field-inherited": (_pdf(lambda doc: pdf_files.add_inherited_field(doc, "MRN", "00482913")), "pdf"),
    "pdf-field-not-shown": (_pdf(lambda doc: pdf_files.add_field(doc, "MRN", "00482913", shown=False)), "pdf"),
    "pdf-properties": (_pdf(lambda doc: doc.add_metadata({"/Subject": MRN})), "pdf"),
    "pdf-xmp": (_pdf(lambda doc: pdf_files.set_xmp(doc, MRN)), "pdf"),
    "pdf-xmp-encrypted": ((pdf_files.FILES / "aes256_opens_without_password.pdf").read_bytes(), "pdf"),
    "pdf-bookmark": (_pdf(lambda doc: doc.add_outline_item(title=MRN, page_number=0)), "pdf"),
    "pdf-print-settings": (_pdf(lambda doc: doc.add_attachment(filename="a.joboptions", data=MRN.encode())), "pdf"),
}


class TestFound:
    @pytest.mark.parametrize("name", FOUND)
    def test_every_format(self, check, name):
        result = check(*FOUND[name])
        assert result.status == FLAGGED, result
        assert "00482913" not in result.detail()

    def test_the_name_of_the_file_does_not_decide(self, check):
        assert check(office.docx(MRN), "txt").status == FLAGGED
        assert check(make_pdf(MRN), "jpg").status == FLAGGED

    def test_all_kinds_are_named(self, check):
        result = check(f"{MRN}\nDOB 3/4/1961\n123-45-6789\npatient name: x".encode(), "txt")
        assert set(result.rules) == {"mrn", "dob", "ssn", "patient-name-label"}
        assert "date of birth" in document_check.kinds(result.rules)

    def test_across_the_border_of_two_pieces(self, check):
        for offset in range(-14, 2, 3):
            text = "a " * ((document_text._WINDOW + offset) // 2) + MRN + " b" * 1000
            assert check(text.encode(), "txt").status == FLAGGED, offset


ORDINARY = (
    "Night float: call 215-555-0134 or pager 4021. Dr. Quill, room 204. Policy 2026-10, page 12. "
    "The medical record must be signed within 24 hours. Verify name and date of birth. "
    "Ask for the MRN before every procedure."
)
ON_CALL = [["Fellow", "Phone", "Date"], ["Ada Quill", "215-555-0134", "2026-10-01"]]


class TestNothingFound:
    @pytest.mark.parametrize("content,extension", [
        (ORDINARY.encode(), "txt"),
        (b"Name,Phone\nAda,215-555-0134\n", "csv"),
        (f"<html><p>{ORDINARY}</p></html>".encode(), "html"),
        (rb"{\rtf1\ansi " + ORDINARY.encode() + rb"\par}", "rtf"),
        (office.docx(ORDINARY, rows=ON_CALL), "docx"),
        (office.xlsx([*ON_CALL, ["Bo", 2155550134, 46296]]), "xlsx"),
        (office.pptx(ORDINARY), "pptx"),
        (office.odt(ORDINARY, rows=ON_CALL), "odt"),
        (make_pdf(ORDINARY[:80]), "pdf"),
    ], ids=["txt", "csv", "html", "rtf", "docx", "xlsx", "pptx", "odt", "pdf"])
    def test_phone_numbers_and_policies_are_fine(self, check, content, extension):
        assert check(content, extension) == document_check.Check(CLEAR)

    def test_a_heading_does_not_reach_into_another_table(self, check):
        rows = [["Step", "What to ask"], ["1", "MRN"], ["2", "Allergies"], ["3", "Floor 4"]]
        assert check(office.docx(rows=rows), "docx").status == CLEAR


class TestNotRead:
    """What cannot be read is said to be unchecked, never clean."""

    @pytest.mark.parametrize("content,extension,note", [
        (b"\xff\xd8\xff\xe0" + bytes(200), "jpg", "image"),
        (b"\x89PNG\r\n\x1a\n" + bytes(200), "png", "image"),
        (b"\x1f\x8b" + bytes(range(256)), "gz", "archive"),
        (office.zipped({"list.txt": MRN}), "zip", "archive"),
        (bytes(range(256)) * 40, "bin", "unknown"),
        (b"\x00\x00\x00\x18ftypmp42" + bytes(200), "mp4", "unknown"),
        (b"\xd0\xcf\x11\xe0" + bytes(600) + "EncryptedPackage".encode("utf-16-le"), "docx", "encrypted"),
        (b"PK\x03\x04 not really a zip", "docx", "damaged"),
        (b"%PDF-1.7 but garbage", "pdf", "damaged"),
        (office.docx(), "docx", "no_text"),
        (b"   \n", "txt", "no_text"),
    ], ids=lambda value: value if isinstance(value, str) else "")
    def test_reason(self, check, content, extension, note):
        result = check(content, extension)
        assert result.status == UNCHECKED
        assert result.notes == (note,)

    def test_a_pdf_with_a_password(self, check):
        for locked in (pdf_files.pdf(MRN, password="x"), (pdf_files.FILES / "aes256_locked.pdf").read_bytes()):
            assert check(locked, "pdf") == document_check.Check(UNCHECKED, (), ("encrypted",))

    def test_a_pdf_with_more_pages_than_it_says(self, check):
        def hide_page(doc):
            doc.root_object["/Pages"][NameObject("/Count")] = NumberObject(1)

        content = pdf_files.pdf("Rotation schedule", MRN, build=hide_page)
        assert check(content, "pdf") == document_check.Check(PARTIAL, (), ("damaged",))

    def test_an_encrypted_archive_member(self, check):
        content = bytearray(office.docx(MRN))
        at = content.find(b"PK\x01\x02")
        content[at + 8] |= 1  # the flag of its first member
        assert check(bytes(content), "docx").notes == ("encrypted",)

    def test_a_scan(self, check):
        assert check(_pdf(pdf_files.add_scan), "pdf") == document_check.Check(PARTIAL, (), ("scan",))

    @pytest.mark.parametrize("content,extension,note", [
        (office.docx("Policy", extra={"word/media/image1.png": b"x"}), "docx", "pictures"),
        (office.docx("Policy", extra={"word/embeddings/list.xlsx": b"x"}), "docx", "attachments"),
        (office.odt("Policy", extra={"Pictures/1.png": b"x"}), "odt", "pictures"),
        (b'<html><p>Policy</p><img src="a.png">', "html", "pictures"),
        (_pdf(lambda doc: pdf_files.add_picture(doc, (100, 100, 400, 400))), "pdf", "pictures"),
        (_pdf(lambda doc: doc.add_attachment(filename="list.csv", data=b"x")), "pdf", "attachments"),
        (_pdf(pdf_files.add_file_comment), "pdf", "attachments"),
        (b"\xd0\xcf\x11\xe0" + bytes(600) + b"Policy of the clinic", "doc", None),
    ], ids=["docx", "docx-embedded", "odt", "html", "pdf", "pdf-attached", "pdf-attached-to-page", "old"])
    def test_partly(self, check, content, extension, note):
        result = check(content, extension)
        if note is None:  # an old Office file is searched, but never called checked
            assert result == document_check.Check(UNCHECKED, (), ("old_office",))
        else:
            assert result == document_check.Check(PARTIAL, (), (note,))


def _bomb() -> bytes:
    """600 MB of XML in under 1 MB."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        with archive.open("word/document.xml", "w", force_zip64=True) as part:
            part.write(f"<w:document {office.W}><w:p><w:t>".encode())
            for _ in range(600):
                part.write(b" " * 1024 * 1024)
    return out.getvalue()


ENTITIES = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa">' + "".join(
    f'<!ENTITY {chr(98 + n)} "{f"&{chr(97 + n)};" * 10}">' for n in range(9)) + "]><x>&j;</x>"


class TestHostile:
    @pytest.mark.parametrize("build", [
        _bomb,
        lambda: office.docx("x", extra={"word/document.xml": ENTITIES}),
        lambda: office.docx("x", extra={"word/document.xml": f"<a {office.W}>" + "<w:tbl>" * 100_000}),
        lambda: office.docx("x", extra={"word/document.xml": "<a>" * 2_000_000}),
        lambda: office.docx("x", extra={"word/document.xml": "<a " + "b" * 30_000_000}),
        lambda: office.zipped({f"word/{n}.xml": "" for n in range(25_000)}),
        lambda: b"{\\rtf1" + b"{" * 15_000_000,
        lambda: ("MRN\t" * 2000 + "\n" + "1234\t" * 2000 + "\n").encode() * 500,
        lambda: b"a" * 30_000_000,
    ], ids=["zip-bomb", "entities", "nested-tables", "nested", "endless-tag", "members", "rtf",
            "label-table", "one-word"])
    def test_ends_in_time_and_is_not_called_clean(self, check, build):
        content, started = build(), time.monotonic()
        result = check(content, "txt")
        assert result.status in (UNCHECKED, PARTIAL, FLAGGED), result
        assert time.monotonic() - started < 35

    @pytest.mark.parametrize("content", [b"<html>x" + b"<" * 15_000_000, b"MRN," * 5_000_000],
                             ids=["tags", "labels"])
    def test_no_rule_is_slow_on_a_large_file(self, check, content):
        started = time.monotonic()
        assert check(content, "csv").status in (CLEAR, PARTIAL)
        assert time.monotonic() - started < 35

    def test_what_was_found_before_it_was_stopped_counts(self, tmp_path, monkeypatch):
        def run(command, **options):
            raise document_check.subprocess.TimeoutExpired(
                command, 1, output=b'{"read": true}\n{"rule": "mrn"}\n{"ru')

        monkeypatch.setattr(document_check.subprocess, "run", run)
        result = document_check.check_file(tmp_path / "x", "")
        assert (result.status, result.rules, result.notes) == (FLAGGED, ("mrn",), ("stopped",))

    def test_a_crash_is_not_a_clean_result(self):
        assert document_check._judge(b"").status == UNCHECKED
        assert document_check._judge(b'{"read": true}\n').status == PARTIAL
        assert document_check._judge(b'{"rule": "x"}\n{"note": "y"}\n[1]\n{"done": true}\n').status == UNCHECKED

    def test_the_reader_gets_no_secrets_and_only_a_few_run(self, tmp_path, monkeypatch):
        seen = {}

        def run(command, **options):
            seen.update(options, command=command)
            raise document_check.subprocess.TimeoutExpired(command, 1)

        monkeypatch.setattr(document_check.subprocess, "run", run)
        document_check.check_file(tmp_path / "x", "pdf")
        assert set(seen["env"]) == {"PYTHONDONTWRITEBYTECODE"}
        monkeypatch.setattr(document_check, "_WAIT_SECONDS", 0.01)
        with pdf_worker._slots, pdf_worker._slots:
            with pytest.raises(document_check.CheckerBusy):
                document_check.check_file(tmp_path / "x", "pdf")


def test_every_reason_and_rule_has_words():
    source = open(document_text.__file__, encoding="utf-8").read()
    import re

    used = set(re.findall(r'note\("(\w+)"\)', source)) | {"image", "archive", "unknown", "stopped", "no_text"}
    assert used == set(document_check.NOTES)
    assert json.loads(document_check.Check(FLAGGED, ("mrn",)).detail()) == {"rules": ["mrn"], "notes": []}
    assert all(phi_guard.describe(rule) for rule in phi_guard.RULE_IDS)
