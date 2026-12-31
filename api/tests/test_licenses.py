"""THIRD-PARTY-NOTICES.md names every package the image installs, and none is copyleft."""

import re
from importlib import metadata
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).resolve().parents[2]
LOCK = REPOSITORY / "api" / "requirements.lock"
NOTICES = REPOSITORY / "THIRD-PARTY-NOTICES.md"
LOCKED = re.findall(r"(?m)^([\w.-]+)==", LOCK.read_text())


def _key(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def test_the_notices_name_what_is_installed():
    table = NOTICES.read_text(encoding="utf-8").partition("## Python packages")[2].partition("Worth knowing")[0]
    named = set()
    for row in re.findall(r"(?m)^\| (?!License|---)[^|]+\| ([^|]+) \|$", table):
        named |= {_key(name.split(",")[0]) for name in re.split(r", (?!with)", row)}
    assert named == {_key(name) for name in LOCKED}


@pytest.mark.parametrize("name", LOCKED)
def test_no_package_is_copyleft(name):
    about = metadata.metadata(name)
    stated = " ".join([about.get("License-Expression") or "", (about.get("License") or "")[:200],
                       *(value for value in about.get_all("Classifier") or [] if value.startswith("License"))])
    assert not re.search(r"(?i)\b(?:[al]?gpl|sspl|general public|non-?commercial)", stated), stated
