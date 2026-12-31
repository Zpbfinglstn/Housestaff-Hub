"""Guesses title, abstract and DOI of an article from its PDF.

Runs only inside the limited process of services/pdf_worker.py.
"""

import re

from config import settings
from services.pdf_reader import Pdf

# Patterns that look like headers/footers or structural noise
_HEADER_FOOTER_PATTERNS = [
    r"\bVolume\b",
    r"\bDOI:?\s",
    r"\bPublished online\b",
    r"\bReceived\b",
    r"\bAccepted\b",
    r"^\d{4,}\s",  # lines starting with a 4+ digit year
    r"\bCopyright\b",
    r"\bAll rights reserved\b",
    r"^[IVX]+\.\s",  # roman numeral sections like "I. Introduction"
]


class PDFExtractor:
    @staticmethod
    def extract_text(pdf: Pdf, max_pages: int | None = None) -> str:
        if max_pages is None:
            max_pages = settings.PDF_MAX_PAGES
        return "\n".join(pdf.page(number).text for number in range(min(max_pages, len(pdf))))

    @staticmethod
    def extract_title(pdf: Pdf) -> str | None:
        # Try metadata first
        title = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]+", " ", pdf.title).strip()
        if any(map(str.isalnum, title)):
            return title
        # Fall back to the largest text on the first page that could be a title
        for number in range(min(2, len(pdf))):
            best, size = None, 0.0
            for block in pdf.page(number).blocks():
                text = block.text.strip()
                if (20 < len(text) < 300 and not text.startswith(("(", "["))
                        and any(map(str.isalpha, text)) and block.size > size * 1.02):
                    best, size = text, block.size
            if best:
                # One line; a word that was divided keeps its hyphen.
                return " ".join(re.sub(r"(?<=\w-)\n(?=\w)", "", best).split())
        return None

    @staticmethod
    def extract_abstract(pdf: Pdf, max_words: int | None = None) -> str:
        if max_words is None:
            max_words = settings.PDF_MAX_ABSTRACT_WORDS
        text = PDFExtractor.extract_text(pdf)
        # Try to find "Abstract" as a standalone section header (on its own line)
        abstract = ""
        for line in text.split("\n"):
            stripped = line.strip()
            if stripped.lower() == "abstract":
                # Found the header — grab text from here onward
                start = text.index(line) + len(line)
                abstract = text[start:].lstrip("\n").strip()
                # Stop at next section header
                for next_section in ["Introduction", "Methods", "Results", "Conclusion", "INTRODUCTION"]:
                    if next_section in abstract:
                        abstract = abstract[: abstract.index(next_section)].strip()
                break

        # Fall back to first N words of body text, but skip header/footer noise
        if not abstract or len(abstract.split()) < 15:
            lines = text.split("\n")
            body_lines = []
            for line in lines:
                stripped = line.strip()
                if not stripped:
                    continue
                # Skip lines matching header/footer patterns
                if any(re.match(p, stripped) for p in _HEADER_FOOTER_PATTERNS):
                    continue
                # Skip very short lines (likely headers)
                if len(stripped.split()) < 4:
                    continue
                # Skip lines that look like journal metadata or citations
                if re.match(r".*\b(abstracts?|volume|pages?|doi:?)\b.*", stripped, re.IGNORECASE):
                    continue
                body_lines.append(stripped)
                # Collect enough content for a meaningful abstract
                if sum(len(l.split()) for l in body_lines) >= max_words:
                    break
            abstract = " ".join(body_lines)

        # Truncate
        words = abstract.split()
        if len(words) > max_words:
            abstract = " ".join(words[:max_words])
        return abstract.strip()

    @staticmethod
    def extract_doi(pdf: Pdf) -> str | None:
        text = PDFExtractor.extract_text(pdf, max_pages=3)
        doi_match = re.search(r"(10\.\d{4,}(?:\.[\d]+)*/[^\s]+)", text)
        if doi_match:
            # Strip trailing punctuation (period, comma, parenthesis, bracket)
            doi = doi_match.group(1).rstrip(".,);:")
            return doi
        return None
