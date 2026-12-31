"""Central PHI guard (spec: "PHI guard (phase 3)").

One mechanism, two tiers, enforced server-side on every free-text input:

- ``identifiers`` — ALL fields: SSN; "MRN"/"medical record" followed by digits;
  "DOB"/"date of birth" followed by a date; "patient name:" style labels.
- ``strict`` — user-authored note-like fields (project title/description/IRB
  notes, tasks, CSV cells, uploaded file names, and later: call notes,
  time-off/swap notes, events, announcements): the identifiers rules plus
  phone numbers, standalone 7–10 digit numbers, age+sex descriptors, the age
  a case is announced by, full dates before 2000, bed/room numbers, and
  "pt <Name>".

Routers use the reusable pydantic annotated types :data:`IdentifierText` /
:data:`StrictText` on schema fields; multipart/CSV/PDF paths and non-schema
values call :func:`require_clean` explicitly. Later routers (call notes,
time-off notes, events, announcements) just use the types.

The 422 message names the rule and never echoes the matched text
(:class:`PhiViolation` is a ``ValueError``, so pydantic turns it into a
validation error whose ``msg`` is this message; ``main.py``'s existing
``RequestValidationError`` handler already strips ``input`` from the body).

Deliberate spec readings:
- Names of people and labels are typed by hand, so they get the strict tier;
  ``program_name`` keeps the identifiers tier. Bare patient names are a known
  false negative at any tier.
- Age+sex and phone blocks apply to strict-tier fields only; an article
  abstract legitimately saying "54-year-old female" is not blocked.
- Numbers that are part of an IRB/PMID/PMCID/DOI/NCT/grant/protocol/registry
  reference never trip the standalone-number rule. A bare "number", "no" or
  "accession" is no such reference: patients have those too.
"""

import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from typing import Annotated

from fastapi import HTTPException
from pydantic import AfterValidator, Field

IDENTIFIERS = "identifiers"
STRICT = "strict"


class PhiViolation(ValueError):
    """Text tripped a PHI rule. Names the rule; never carries the match."""

    def __init__(self, rule_id: str, description: str) -> None:
        self.rule_id = rule_id
        self.description = description
        super().__init__(
            f"{description} (rule: {rule_id}) — patient information is not allowed"
        )


# ── Normalisation ─────────────────────────────────────
# Rules run on a cleaned copy, so text that merely *looks* like an identifier
# is caught too. The stored text is never changed.
_LOOKALIKES = str.maketrans(
    "АВЕКМНОРСТУХІЅЈаеорсухіѕј" "ΑΒΕΖΗΙΚΜΝΟΡΤΥΧο" "−⁃_",
    "ABEKMHOPCTYXISJaeopcyxisj" "ABEZHIKMNOPTYXo" "-- ",
)


def _clean_char(char: str) -> str:
    category = unicodedata.category(char)
    if category in ("Cf", "Mn", "Me"):  # zero-width, soft hyphen, combining marks
        return ""
    if category == "Pd":  # every kind of dash
        return "-"
    if category == "Nd":  # digits of any script
        return str(unicodedata.digit(char))
    return char


def normalize(text: str) -> str:
    """The copy of ``text`` that rules are matched against.

    Runs of spaces collapse to one, which also keeps the patterns below linear.
    """
    if not text.isascii():
        text = "".join(map(_clean_char, unicodedata.normalize("NFKD", text)))
    text = text.translate(_LOOKALIKES)
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"[^\S\n]+", " ", text))


# ── identifiers tier ──────────────────────────────────
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
# What people write between a label and its value: "MRN is: (0048...", "no. = 12".
_FILL = (r"(?:[\s:=#.,;/\\|&+<>{}()\[\]'\"\u2018\u2019\u201c\u201d*-]"
         r"|number\b|num\b|no\b|is\b|was\b){0,12}")
_SSN = re.compile(
    # Not after "digit-": +81-138-43-2000 is a telephone number in a paper.
    r"(?<!\d)(?<!\d-)\d{3}-\d{2}-\d{4}(?!\d)"
    r"|(?i:\bssn\b)[\s:#.-]{0,12}\d{3}[\s.-]?\d{2}[\s.-]?\d{4}(?!\d)"
)
_MRN = re.compile(
    # "mRNA 1273" is a vaccine, not a record number.
    r"(?i)\b(?:m\W?r\W?n(?!a)s?|medical\s+records?\s*(?:number|num\b|no\b|#))"
    + _FILL + r"[a-z]?\d(?:[\s-]?\d){2,}"
    # "medical records 2015-2020" and "medical records. 120 patients" are prose.
    r"|\bmedical\s+records?[\s:=#-]{0,12}(?!(?:19|20)\d\d\b)[a-z]?\d{3,}"
    r"|\bmr\s?#" + _FILL + r"[a-z]?\d{4,}"
    r"|\b(?:patient|pt|chart|hospital|account|acct|encounter)\s?(?:#|id\b|no\b|num\b|number\b)"
    + _FILL + r"[a-z]{0,2}\d{5,}"
)
_DOB = re.compile(
    r"(?i)\b(?:dob|d\.\s?o\.\s?b\b|date\s+of\s+birth|birth\s?date)" + _FILL
    + r"(?:\d|" + _MONTH + r"[\s.,]{0,2}\d)"
    r"|\bborn(?:\s+on)?[\s:]+\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"
)
_PATIENT_NAME_LABEL = re.compile(
    r"(?i)\b(?:patient|pt)\.?\s*(?:'s)?\s*name\b\s*[:#=-]"
    r"|\bname\s+of\s+(?:the\s+)?patient\b\s*[:#=-]"
)

# ── strict-tier additions ─────────────────────────────
_SPACED_SSN = re.compile(r"(?<!\d)\d{3}[ .]\d{2}[ .]\d{4}(?!\d)")
# Published cohorts are "born 1 January 1980"; in a note it is one person.
_BORN = re.compile(
    r"(?i)\bborn(?:\s+on)?[\s:]+(?:" + _MONTH + r"\.?\s\d{1,2}(?:st|nd|rd|th)?,?\s\d{4}"
    r"|\d{1,2}(?:st|nd|rd|th)?\s" + _MONTH + r"\.?,?\s\d{4})"
)
# Nothing in a program's schedule happens on a day before 2000; people are born on one.
_OLD_DATE = re.compile(
    r"(?i)(?<![\d/.-])(?:\d{1,2}[/.-]\d{1,2}[/.-]19\d\d|19\d\d[/.-]\d{1,2}[/.-]\d{1,2})(?![\d/-])"
    r"|\b" + _MONTH + r"\.?\s\d{1,2}(?:st|nd|rd|th)?,?\s19\d\d\b"
    r"|(?<!\d)\d{1,2}(?:st|nd|rd|th)?\s" + _MONTH + r"\.?,?\s19\d\d\b"
)
_PHONE = re.compile(
    r"(?<!\d)(?:\+?1[\s./-]?)?(?:\(\d{3}\)\s?|\d{3}[\s./-])\d{3}[\s./-]\d{4}(?!\d)"
    r"|(?<!\w)\+\d{10,15}(?!\d)"
)
_STANDALONE_NUMBER = re.compile(r"(?<![\w.])(?<!\d-)\d{7,10}(?!\w)")
_REFERENCE_CONTEXT = re.compile(
    r"(?i)\b(?:irb|pmid|pmcid|doi|nct|grants?|protocols?|registr(?:y|ies)|trials?|studies)"
    r"(?:[\s:#.-]|number|num|no){0,10}$"
)
_YEARS_OLD = r"\d{1,3}[\s-]?(?:y\.?\s?o\b\.?|y[/-]o\b|yo(?=[mf]\b)|yrs?\.?[\s-]?old|years?[\s-]?old)"
_AGE_SEX = re.compile(
    r"(?i)\b" + _YEARS_OLD + r"[\s,.-]{0,3}(?:m|f|male|female|man|woman|boy|girl)\b"
    r"|\b(?:male|female|man|woman|boy|girl|m|f)[\s,]{1,3}(?:aged?\s)?" + _YEARS_OLD
    # bare "58 M with ..." only when clinical phrasing follows
    + r"|\b\d{1,3}\s?[mf]\b\s+(?:with\b|w/|p/w\b|s/p\b|c/o\b|h/o\b|presenting\b|admitted\b)"
)
# How a case is announced: "54 yo GI bleed", "54M GI bleed". The short form only in
# capitals and from 30 up: "10F" and "24F" are sizes of a catheter.
_CASE_AGE = re.compile(
    r"(?i:\b\d{1,3}[\s-]?(?:yo\b|y/o\b|y\.\s?o\b))"
    r"|(?i:\b\d{1,3}[\s-]?years?[\s-]?old\s(?:with|w/|presenting|admitted|who|s/p|pt|patient)\b)"
    r"|(?<![\w$\u20ac\u00a3.,-])[3-9]\d[MF]\b"
    r"(?!\s(?:French|Fr|chest|catheter|sheath|stent|tube|drain|dilator|scope)\b)"
)
# A bed is a patient location; a room number alone is usually a conference room.
_BED_ROOM = re.compile(
    r"(?i)\bbed[\s:#.-]*\d+[a-z]?\b"
    r"|\b(?:room|rm)[\s:#.-]*\d+[a-z]?[\s,]*bed\b"
    r"|\b(?:patient|pt)\b[^.;\n]{0,20}\b(?:room|rm)[\s:#.-]*\d+"
)
_PT_NAME = re.compile(
    r"\b[Pp][Tt]\.?\s+(?!(?:Education|Safety|Handout|Care|Satisfaction|Experience|"
    r"Reported|Outcomes|Centered|Population|Selection|Portal|Flow|Volume|Instructions)\b)"
    r"[A-Z][a-z]+\b"
    r"|\b(?i:patient):\s*[A-Z][a-z]+[ ,]+[A-Z][a-z]+\b"
)


def _standalone_number(text: str) -> re.Match | None:
    """7–10 digit runs, exempting IRB/PMID/DOI/grant-style references."""
    for match in _STANDALONE_NUMBER.finditer(text):
        # Only the words just before the number matter; looking at the whole
        # text again for every number would be quadratic.
        if not _REFERENCE_CONTEXT.search(text[max(0, match.start() - 40): match.start()]):
            return match
    return None


_RULES: tuple[tuple[str, str, "re.Pattern | Callable[[str], re.Match | None]"], ...] = (
    ("ssn", "US Social Security number", _SSN),
    ("mrn", "medical record number (MRN)", _MRN),
    ("dob", "date of birth", _DOB),
    ("patient-name-label", "patient name label", _PATIENT_NAME_LABEL),
    ("ssn-spaced", "US Social Security number", _SPACED_SSN),
    ("birth-date", "date of birth", _BORN),
    ("old-date", "full date before 2000, as in a date of birth", _OLD_DATE),
    ("phone-number", "phone number", _PHONE),
    ("standalone-number", "standalone 7-10 digit number", _standalone_number),
    ("age-sex-descriptor", "age and sex descriptor", _AGE_SEX),
    ("case-age", "age of a patient", _CASE_AGE),
    ("bed-room-number", "bed or room number", _BED_ROOM),
    ("patient-reference", "patient reference (pt <name>)", _PT_NAME),
)

_TIER_RULES: dict[str, tuple[str, ...]] = {
    IDENTIFIERS: ("ssn", "mrn", "dob", "patient-name-label"),
    STRICT: tuple(rule_id for rule_id, _, _ in _RULES),
}

_BY_ID = {rule_id: (description, matcher) for rule_id, description, matcher in _RULES}
RULE_IDS = frozenset(_BY_ID)


def _matcher_for(rule_id: str) -> Callable[[str], re.Match | None]:
    matcher = _BY_ID[rule_id][1]
    if callable(matcher) and not isinstance(matcher, re.Pattern):
        return matcher
    return lambda text, _p=matcher: _p.search(text)


def _violations(text: str | None, tier: str) -> Iterator[str]:
    if tier not in _TIER_RULES:
        raise ValueError(f"unknown PHI tier: {tier}")
    if text:
        text = normalize(text)
        yield from (rule_id for rule_id in _TIER_RULES[tier] if _matcher_for(rule_id)(text))


def find_violation(text: str | None, tier: str) -> tuple[str, str] | None:
    """Return ``(rule_id, description)`` of the first tripped rule, else None."""
    rule_id = next(_violations(text, tier), None)
    return (rule_id, describe(rule_id)) if rule_id else None


def find_all(text: str | None, tier: str) -> list[str]:
    """The id of every tripped rule, for a warning that names all kinds."""
    return list(_violations(text, tier))


def describe(rule_id: str) -> str:
    """What the rule looks for, in words: "date of birth"."""
    return _BY_ID[rule_id][0]


def check_text(text: str | None, tier: str) -> None:
    """Raise :class:`PhiViolation` if ``text`` trips a rule at ``tier``."""
    violation = find_violation(text, tier)
    if violation:
        raise PhiViolation(*violation)


def require_clean(text: str | None, tier: str) -> None:
    """Like :func:`check_text` but raises HTTP 422 (for explicit router calls)."""
    try:
        check_text(text, tier)
    except PhiViolation as exc:
        raise HTTPException(status_code=422, detail=str(exc))


def check_all(values: Iterable[str | None], tier: str) -> None:
    """Check every value (e.g. parsed CSV cells); first violation wins."""
    for value in values:
        check_text(value, tier)


# ── reusable pydantic types (the central mechanism) ───
def _validator(tier: str) -> Callable[[str], str]:
    def _check(value: str) -> str:
        check_text(value, tier)
        return value

    return _check


# The length is checked first, so the rules never run on an enormous text.
MAX_TEXT = 20_000
IdentifierText = Annotated[
    str, Field(max_length=MAX_TEXT), AfterValidator(_validator(IDENTIFIERS))
]
StrictText = Annotated[str, Field(max_length=MAX_TEXT), AfterValidator(_validator(STRICT))]
