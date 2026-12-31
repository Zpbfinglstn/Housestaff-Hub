"""Passwords that anybody would try first. No database, no hashing.

Length alone lets "ChiefResident2026" through. What counts here is what is left of
a password without common words (``common_passwords.txt``), words an outsider knows
(the program's and the person's name), rows of keys, digits and punctuation.
"""

import re
import unicodedata
from collections.abc import Iterable
from functools import cache
from pathlib import Path

_LIST = Path(__file__).with_name("common_passwords.txt")
_MIN_WORD = 4
# Fewer letters than this beside common words do not make a password hard to guess.
_ENOUGH_LETTERS = 4
# Four words picked at random are a good password, also when each of them is common.
_ENOUGH_WORDS = 4
_FEW_CHARACTERS = 5

EASY = ("is too easy to guess: it is made of common words, names, numbers or keys next to "
        "each other. Try four random words")
REPEATS = "is too easy to guess: it repeats itself. Try four random words"

# (the row, how long a piece of it must be to count)
_ROWS = (("abcdefghijklmnopqrstuvwxyz", 4), ("01234567890", 4), ("qwertyuiop", 5), ("asdfghjkl", 5),
         ("zxcvbnm", 5), ("1qaz2wsx3edc4rfv5tgb6yhn7ujm8ik9ol0p", 5), ("!@#$%^&*()_+", 4))
# "P@ssw0rd": what people write instead of letters. 1 is read both as i and as l.
_SWAPS = [str.maketrans("013457@$", f"o{one}eastas") for one in "il"]


def _plain(text: str) -> str:
    """Lower case, without accents."""
    letters = unicodedata.normalize("NFKD", text)
    return "".join(c for c in letters if not unicodedata.combining(c)).casefold()


def _letters(text: str) -> str:
    return "".join(c for c in text if c.isalpha())


def _any_of(words: Iterable[str]) -> re.Pattern:
    return re.compile("|".join(map(re.escape, sorted(words, key=len, reverse=True))))


@cache
def _common_words() -> frozenset[str]:
    lines = _LIST.read_text(encoding="utf-8").splitlines()
    return frozenset(word for line in lines if not line.startswith("#") for word in line.split())


@cache
def _rows() -> re.Pattern:
    pieces = {way[at:at + size] for row, size in _ROWS for way in (row, row[::-1])
              for at in range(len(way) - size + 1)}
    return _any_of(pieces)


def _without_rows(text: str) -> str:
    """Pieces overlap ("abcde" is "abcd" and "bcde"), so mark first, then cut."""
    inside = set()
    for at in range(len(text)):
        if found := _rows().match(text, at):
            inside.update(range(at, found.end()))
    return "".join(c for at, c in enumerate(text) if at not in inside)


def _repeats(text: str) -> bool:
    packed = "".join(c for c in text if c.isalnum())
    return len(set(text)) < _FEW_CHARACTERS or (
        len(packed) > 1 and (packed + packed).find(packed, 1) < len(packed))


def _is_easy(text: str, words: re.Pattern) -> bool:
    rest = _without_rows(text)
    if rest != text and len(_letters(rest)) < _ENOUGH_LETTERS:
        return True
    if re.fullmatch(r"[\d\s()+\-./,:]+", text):  # a phone number, dates
        return True
    # Digits at the end are mostly a year or a counter, not letters in disguise.
    ends = rest.rstrip("0123456789!?.*#-_ ")
    for reading in {rest, *(t.translate(swap) for t in (rest, ends) for swap in _SWAPS)}:
        letters = _letters(reading)
        found = set(words.findall(letters))
        if found and len(found) < _ENOUGH_WORDS and (
                len(words.sub("", letters)) < _ENOUGH_LETTERS):
            return True
    return False


def problem(password: str, known: Iterable[str] = ()) -> str | None:
    """Why this password is easy to guess, to be put after "The password", or None.

    ``known`` are texts an outsider can find out, such as the name of the program.
    """
    text = _plain(password)
    if _repeats(text):
        return REPEATS
    parts = {_letters(part) for name in known for part in _plain(name).split()}
    words = _common_words() | {part for part in parts if len(part) >= _MIN_WORD}
    return EASY if _is_easy(text, _any_of(words)) else None
