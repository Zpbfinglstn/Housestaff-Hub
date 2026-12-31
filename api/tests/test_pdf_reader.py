"""What services/pdf_reader.py makes of a page, and how the app finds title and abstract."""

import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from pypdf.generic import NameObject, NumberObject

import pdf_files
from services import document_check, pdf_worker, text_pdf

API_DIR = Path(pdf_worker.__file__).resolve().parents[1]


@pytest.fixture
def stored(tmp_path):
    def store(content: bytes) -> Path:
        path = tmp_path / "stored.pdf"
        path.write_bytes(content)
        return path

    return store


@pytest.fixture
def text(stored):
    return lambda content: pdf_worker.read_text(stored(content), 100_000)[0]


SENTENCES = [f"Sentence number {n} about the invented patients of the cohort" for n in range(6)]


class TestText:
    @pytest.mark.parametrize("turn", [0, 90, 180, 270])
    @pytest.mark.parametrize("sideways", [False, True])
    def test_lines_stay_in_order_however_the_page_is_turned(self, text, turn, sideways):
        def build(doc):
            for n, sentence in enumerate(SENTENCES):
                place = (100 + 15 * n, 700) if sideways else (72, 100 + 15 * n)
                pdf_files.write_at(doc, *place, sentence, sideways=sideways)
            doc.pages[0].rotate(turn)

        assert text(pdf_files.pdf("", build=build)).split("\n") == SENTENCES

    def test_columns_are_read_one_after_the_other(self, text):
        def build(doc):
            for x, side in ((72, "Left"), (320, "Right")):
                for n in range(4):
                    pdf_files.write_at(doc, x, 100 + 14 * n, f"{side} column, line {n}")

        assert text(pdf_files.pdf("", build=build)).split("\n") == [
            f"{side} column, line {n}" for side in ("Left", "Right") for n in range(4)]

    def test_a_divided_word_keeps_its_hyphen_and_line(self, text):
        """PDFium has a character of its own for this, which no rule would know."""
        assert text(text_pdf.write("Placebo-controlled endo-\nscopy")) == "Placebo-controlled endo-\nscopy"

    def test_letters_without_a_meaning_are_not_guessed(self, stored):
        path = stored(pdf_files.pdf("Rounds in the morning", build=pdf_files.use_unnamed_letters))
        assert document_check.check_file(path, "pdf").status != document_check.CLEAR
        assert "Rounds" not in pdf_worker.read_text(path, 1000)[0]

    def test_special_characters_survive_the_writer(self, text):
        written = "Crohn’s (ileitis) \\ 5–10 µg, naïve"
        assert text(text_pdf.write(written)) == written

    def test_a_long_text_goes_on_on_the_next_page(self, stored):
        words = " ".join(f"word{n}" for n in range(3000))
        read, cut = pdf_worker.read_text(stored(text_pdf.write(words)), 100_000)
        assert not cut and read.split() == words.split()


class TestArticle:
    def _article(self, doc):
        for y, size, line in (
                (40, 8, "J Imaginary Med 2026;12:1-9, an invented journal"), (80, 18, "Timing of Endoscopy in Acute Upper"),
                (101, 18, "Gastro-"), (122, 18, "intestinal Bleeding"), (150, 10, "A. Quill, B. Example and C. Mock"),
                (170, 9, "doi: 10.1056/NEJMoa1912484."), (200, 12, "Abstract")):
            pdf_files.write_at(doc, 72, y, line, size=size)
        for n, sentence in enumerate(SENTENCES):
            pdf_files.write_at(doc, 72, 215 + 12 * n, sentence, size=10)
        pdf_files.write_at(doc, 72, 310, "Introduction", size=12)
        pdf_files.write_at(doc, 72, 325, "Not part of the abstract.", size=10)

    def test_title_abstract_and_doi(self, stored):
        found = pdf_worker.inspect_pdf(stored(pdf_files.pdf("", build=self._article)))
        assert found == {"title": "Timing of Endoscopy in Acute Upper Gastro-intestinal Bleeding",
                         "abstract": "\n".join(SENTENCES), "doi": "10.1056/NEJMoa1912484"}

    def test_the_title_in_the_properties_comes_first(self, stored):
        def build(doc):
            self._article(doc)
            doc.add_metadata({"/Title": " The title in the properties "})

        assert pdf_worker.inspect_pdf(stored(pdf_files.pdf("", build=build)))["title"] == "The title in the properties"

    def test_a_broken_title_is_no_obstacle(self, stored):
        """Half a character in it cannot be stored or sent."""
        found = pdf_worker.inspect_pdf(stored(pdf_files.pdf("Hello", build=pdf_files.set_broken_title)))
        assert found["title"].encode() and found["title"].startswith("A")

    def test_a_title_without_a_letter_is_none(self, stored):
        def build(doc):
            self._article(doc)
            doc.add_metadata({"/Title": "\x01\x02 --"})

        assert pdf_worker.inspect_pdf(stored(pdf_files.pdf("", build=build)))["title"].startswith("Timing of")


MRN = "MRN: 00482913"
LINE = "Page 7 of the plan"


def _beside(text, gap, size=11):
    """Text right after a line, closer than the space between two words."""
    def build(doc):
        pdf_files.write_at(doc, 72, 300, LINE)
        pdf_files.write_at(doc, 72 + text_pdf._width(LINE, 11) + gap, 300, text, size=size)
    return build


def _sideways(text):
    """Text up the page, below the middle of a line."""
    def build(doc):
        pdf_files.write_at(doc, 72, 82, "Rotation schedule for the first quarter of the year")
        pdf_files.write_at(doc, 300, 442, text, sideways=True)
    return build


class TestIdentifiers:
    @pytest.mark.parametrize("build", [
        _beside(MRN, 1.5), _beside(MRN, 0.5, size=8), _beside("Medical record number 00482913", 1.5),
        _sideways(MRN), _sideways("Date of birth: 3/4/1961"),
        lambda doc: pdf_files.add_loose_field(doc, "MRN", "00482913"),
        lambda doc: (pdf_files.write_at(doc, 72, 300, MRN), pdf_files.use_unnamed_letters(doc)),
        lambda doc: (pdf_files.write_at(doc, 72, 300, MRN), pdf_files.set_broken_title(doc)),
    ], ids=["beside", "beside-small", "beside-record", "sideways", "sideways-birth", "field-without-form",
            "unnamed-letters", "broken-title"])
    def test_found_as_before_pdfium(self, stored, build):
        path = stored(pdf_files.pdf("Rotation schedule", build=build))
        assert document_check.check_file(path, "pdf").status == document_check.FLAGGED
        with pytest.raises(pdf_worker.PdfRejected, match="patient information"):
            pdf_worker.inspect_pdf(path)

    def test_in_a_bookmark_however_deep(self, stored):
        def build(doc):
            parent = None
            for _ in range(150):
                parent = doc.add_outline_item(title="Part", page_number=0, parent=parent)
            doc.add_outline_item(title=MRN, page_number=0, parent=parent)

        assert document_check.check_file(stored(pdf_files.pdf("Hello", build=build)), "pdf").status == document_check.FLAGGED

    def test_ordinary_words_side_by_side_are_none(self, stored):
        path = stored(pdf_files.pdf("Rotation schedule", build=_beside("patients named in chart 7", 1.5)))
        assert document_check.check_file(path, "pdf").status == document_check.CLEAR


def test_a_page_listed_twice_is_no_damage(stored):
    def build(doc):
        tree = doc.root_object["/Pages"]
        tree["/Kids"].append(tree["/Kids"][0])
        tree[NameObject("/Count")] = NumberObject(2)

    path = stored(pdf_files.pdf("Hello", build=build))
    assert pdf_worker.inspect_pdf(path)
    assert document_check.check_file(path, "pdf").status == document_check.CLEAR


def test_a_large_file_is_read_without_a_copy(stored, monkeypatch):
    from services import pdf_reader

    path = stored(pdf_files.pdf("Hello", build=lambda doc: pdf_files.set_xmp(doc, MRN)))
    monkeypatch.setattr(pdf_reader, "_MAX_COPY", 0)
    monkeypatch.setattr(pdf_reader.pdfium.PdfDocument, "save", None)
    with pdf_reader.Pdf(path) as pdf:
        assert MRN in "".join(pdf.buried())


def _multiplying(doc):
    """Drawings that contain each other ten times, twelve levels deep."""
    drawing = pdf_files._drawing(doc, b"BT ET", {})
    for _ in range(12):
        drawing = pdf_files._drawing(doc, b"/X Do " * 10, {"/X": drawing})
    doc.pages[0]["/Resources"][NameObject("/XObject")] = pdf_files._dictionary({"/X": drawing})
    pdf_files.draw(doc, b"/X Do")


def _unpacks_to_gigabytes(doc):
    import zlib

    packer = zlib.compressobj(9)
    data = b"".join(packer.compress(b"0 0 m 9 9 l S \n" * 70_000) for _ in range(2000)) + packer.flush()
    stream = pdf_files._stream(doc, data, {"/Filter": NameObject("/FlateDecode")})
    doc.pages[0][NameObject("/Contents")] = stream


class TestLimits:
    @pytest.mark.parametrize("build", [_unpacks_to_gigabytes, _multiplying])
    def test_a_hostile_file_ends_in_time(self, stored, build):
        path, started = stored(pdf_files.pdf("Hello", build=build)), time.monotonic()
        with pytest.raises(pdf_worker.PdfUnreadable):
            pdf_worker.inspect_pdf(path)
        assert document_check.check_file(path, "pdf").status != document_check.CLEAR
        assert time.monotonic() - started < 70

    def test_the_app_itself_never_loads_the_pdf_library(self):
        """PDFium must not run in several threads, and the app has many."""
        code = "import main, sys; from services import seed_demo, document_check, pdf_worker\n" \
               "print([name for name in sys.modules if name.startswith(('pypdf', 'pypdfium2'))])"
        done = subprocess.run([sys.executable, "-c", code], cwd=API_DIR, capture_output=True, text=True, timeout=120)
        assert done.stdout.strip() == "[]", done.stderr

    def test_a_reading_process_has_one_thread(self, stored):
        """Nothing the reader imports starts a thread that could call PDFium too."""
        path = stored(text_pdf.write("Hello"))
        code = ("import sys, threading; from pathlib import Path; from services.pdf_reader import Pdf\n"
                "from services import document_text, pdf_extractor\n"
                "with Pdf(Path(sys.argv[1])) as pdf: pdf.page(0).text, pdf.buried()\n"
                "print(threading.active_count(), len(list(Path('/proc/self/task').iterdir())))")
        done = subprocess.run([sys.executable, "-c", code, str(path)], cwd=API_DIR, capture_output=True, text=True, timeout=60)
        if not Path("/proc/self/task").exists():
            pytest.skip("counts threads the way Linux does")
        assert done.stdout.split() == ["1", "1"], done.stderr

    def test_several_uploads_at_once(self, stored):
        path, results = stored(text_pdf.write(*SENTENCES)), []
        threads = [threading.Thread(target=lambda: results.append(pdf_worker.read_text(path, 10_000)[0]))
                   for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert results == ["\n".join(SENTENCES)] * 6
