"""Starter label sets for every ACGME specialty, from ``api/data_specialties/``.

``index.json`` is ACGME's own list: heading -> the subspecialties under it. A
subspecialty can stand under several headings, as Sleep Medicine does.
``common.json`` holds the study-type labels that come with every set. Every
other file maps specialty names to ``{topic label: [keywords]}``; which file a
specialty is in does not matter, only that it is in one.

Keywords are lowercase beginnings of words ("nephro" finds "nephrology"). Those
of three letters or fewer have to be the whole word: see ``keyword_pattern``.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data_specialties"
_INDEX = "index.json"
_COMMON = "common.json"

NO_SET = "none"
DEFAULT_SET = "Internal Medicine"


def _load(name: str) -> dict:
    with open(DATA_DIR / name, encoding="utf-8") as handle:
        return json.load(handle)


@lru_cache
def headings() -> dict[str, list[str]]:
    """Heading -> specialty names, the heading's own specialty first."""
    return {name: [name, *under] for name, under in _load(_INDEX)["specialties"].items()}


@lru_cache
def common_labels() -> dict[str, list[str]]:
    """Study-type labels applied with every specialty set."""
    return _load(_COMMON)["common"]


@lru_cache
def specialty_topics() -> dict[str, dict[str, list[str]]]:
    """Specialty name -> {topic label: keywords}."""
    topics: dict[str, dict[str, list[str]]] = {}
    for path in sorted(DATA_DIR.glob("*.json")):
        if path.name in (_INDEX, _COMMON):
            continue
        for specialty, labels in _load(path.name).items():
            if specialty in topics:
                raise ValueError(f"specialty {specialty!r} defined in more than one file")
            topics[specialty] = labels
    return topics


@lru_cache
def starter_sets() -> dict[str, list[str]]:
    """Set name (the exact specialty name, or ``none``) -> ordered labels."""
    common = list(common_labels())
    return {NO_SET: [], **{name: [*labels, *common] for name, labels in specialty_topics().items()}}


def known_set(name: str) -> str:
    """Pydantic validator: the name of a starter set, exactly as listed."""
    if name not in starter_sets():
        raise ValueError("choose a specialty from the list")
    return name


@lru_cache
def keyword_map() -> dict[str, list[str]]:
    """Label -> keywords. A label that several specialties share gets them all."""
    keywords: dict[str, list[str]] = {}
    for labels in [*specialty_topics().values(), common_labels()]:
        for label, words in labels.items():
            known = keywords.setdefault(label, [])
            known.extend(word for word in words if word not in known)
    return keywords


@lru_cache(maxsize=None)
def _pattern(label: str) -> re.Pattern:
    parts = [re.escape(word) + (r"s?(?!\w)" if len(word) <= 3 else "")
             for word in keyword_map()[label]]
    return re.compile(r"(?<!\w)(?:" + "|".join(parts) + ")")


def mentions(label: str, text: str) -> bool:
    """Whether lowercase ``text`` has one of the label's keywords.

    Only at the start of a word: "rct" is not in "infarction". The shortest ones
    are abbreviations and have to end there too: "als" is not in "also".
    """
    return label in keyword_map() and _pattern(label).search(text) is not None
