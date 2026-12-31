"""Parser for the monthly clinical rotation schedule CSV.

The file is organized into weekly blocks:

1. A header row with one day per column, e.g. ``Mon Aug 31``, ``Tues Sept 1`` …
   Its first cell may hold anything (``Name``, ``Ā``, nothing).
2. One row per fellow: first cell ``Name (rotation)``, remaining cells are that
   day's assignment(s). Any number of people may share a rotation and a day. One
   person may have several rows; a row that says the same again is left out.
3. The next header row starts the next week, with or without a blank row before
   it. A week may come again further down, for example once per team.
   All-placeholder rows at the bottom of the file are ignored.

``sample_csv`` writes such a file. The upload dialog shows it, so keep the two
in step.

Assignment-cell rules:
- Contains ``/`` → split on the **first** ``/``: before = AM, after = PM.
- No ``/`` → all-day assignment (stored as ``am`` with ``pm=None``).
- Free-form detail (times, ``(EAST)`` suffixes, ``+ Moradi 111 Scopes``) is kept
  verbatim as display text.

Year inference (fixed format omits years): each day label carries the weekday
it falls on (``Mon Aug 31``). The year is the one in {today-1, today, today+1}
where that weekday matches, nearest to today; with no weekday match, the
nearest year wins. Resolved dates stay monotonic across a December→January
wrap (e.g. Mon Dec 29 2025 → Thurs Jan 1 2026).
"""

import csv
import io
import re
from collections.abc import Collection
from datetime import date, timedelta

from services import clock

# The first three letters identify the day: "Tue", "Tues." and "Tuesday" all work.
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}

MAX_PEOPLE = 500

_NOTHING_FOUND = (
    "No rotation schedule found. Each week starts with a row of days, like "
    "'Name, Mon Aug 31, Tue Sep 1, ...', followed by one row per person"
)

_MONTH_FULL_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

MONTHS_FULL = {name.lower(): number for number, name in enumerate(_MONTH_FULL_NAMES, 1)}

_DAY_LABEL_RE = re.compile(
    r"^(?P<weekday>mon|tue|tues|wed|weds|thu|thur|thurs|fri|sat|sun"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\.?,?"
    r"\s+(?P<month>[A-Za-z]+)\.?\s+(?P<day>\d{1,2})$",
    re.IGNORECASE,
)


def _normalize_whitespace(text: str) -> str:
    """Collapse runs of whitespace (incl. non-breaking space) to single spaces and trim."""
    return re.sub(r"[\s\u00a0]+", " ", text.strip()).strip()


def _resolve_years(labels: list[tuple[int, int, int]], today: date,
                   header_starts: Collection[int] = ()) -> list[date]:
    """Resolve concrete dates for the day labels of all header rows.

    The fixed format omits years. Each label carries the weekday it falls on
    (``Mon Aug 31`` → weekday 0). Choose the year in {today-1, today, today+1}
    where that weekday matches, nearest to today; when no year matches the
    weekday (or the date is invalid, e.g. Feb 29 in a common year), fall back
    to the nearest year.

    A date before the one to its left is a December→January wrap or a mistyped
    weekday, and gets the year closest to that neighbour. Only a new header row
    (``header_starts``: positions in ``labels``) may go back in time: the same
    weeks can come again for another team.
    """
    resolved = []
    prev = None
    for position, (weekday, month, day) in enumerate(labels):
        window = []
        for year in (today.year - 1, today.year, today.year + 1):
            try:
                window.append(date(year, month, day))
            except ValueError:
                continue
        if not window:
            raise ValueError(f"Cannot resolve {month}/{day} near {today.isoformat()}")
        matching = [d for d in window if d.weekday() == weekday]
        candidates = matching or window
        best = min(candidates, key=lambda d: abs((d - today).days))
        if prev is not None and best < prev and not (matching and position in header_starts):
            best = min(window, key=lambda d: abs((d - prev).days))
        resolved.append(best)
        prev = best
    return resolved


def _parse_header_row(row: list[str]) -> dict[int, tuple[int, int, int]] | None:
    """Return {column: (weekday, month, day)} for a weekday header row, else None.

    Columns count from the one after the name; one without a day is left out.
    """
    labels = {column: _normalize_whitespace(cell) for column, cell in enumerate(row[1:])
              if _normalize_whitespace(cell)}
    if not labels:
        return None
    parsed = {}
    for column, label in labels.items():
        match = _DAY_LABEL_RE.match(label)
        if not match:
            return None
        month_key = match.group("month").lower()
        month = MONTHS.get(month_key) or MONTHS_FULL.get(month_key)
        if month is None:
            return None
        weekday = WEEKDAYS.index(match.group("weekday")[:3].lower())
        parsed[column] = (weekday, month, int(match.group("day")))
    return parsed


def _split_assignment(cell: str) -> tuple[str | None, str | None]:
    """Split a day cell into (am, pm) on the first ``/``; no ``/`` → all-day."""
    text = _normalize_whitespace(cell)
    if not text:
        return None, None
    if "/" in text:
        am, pm = text.split("/", 1)
        am = _normalize_whitespace(am) or None
        pm = _normalize_whitespace(pm) or None
        return am, pm
    return text, None


def _build_month_label(start: date, end: date) -> str:
    """Human-friendly range label, e.g. 'September 2026' or 'August–October 2025/2026'."""
    if start.month == end.month and start.year == end.year:
        return f"{_MONTH_FULL_NAMES[start.month - 1]} {start.year}"
    if start.year == end.year:
        return f"{_MONTH_FULL_NAMES[start.month - 1]}–{_MONTH_FULL_NAMES[end.month - 1]} {start.year}"
    return f"{_MONTH_FULL_NAMES[start.month - 1]} {start.year}–{_MONTH_FULL_NAMES[end.month - 1]} {end.year}"


def parse_rotation_csv(content: str, today: date | None = None) -> dict:
    """Parse a rotation schedule CSV into the normalized structure.

    Returns::

        {
          "month_label": "August–October 2025/2026",
          "years": [2025, 2026],
          "start_date": "2025-08-31",
          "end_date": "2026-10-02",
          "fellows": ["Jordan", "Taylor", ...],
          "entries": [
            {"date": "2025-08-31", "fellow_name": "Riley", "rotation": "GEN IBD",
             "am": "Rivera Scope AM", "pm": "Fellow Clinic PM"},
            ...
          ],
          "repeated_rows": 0,  # rows with something another row said already
        }

    Raises ``ValueError`` when no recognizable header/data rows are found.
    """
    if today is None:
        today = clock.today()

    # Tolerate a UTF-8 BOM; the sample file's leading placeholder cell may also
    # be a stray non-breaking space (0xA0), which normalizes to whitespace.
    content = content.lstrip("\ufeff")
    rows = list(csv.reader(content.replace("\r\n", "\n").replace("\r", "\n").splitlines()))

    entries: list[dict] = []
    fellows: list[str] = []
    saw_block = False

    # Pass 1: collect each weekly block's day labels and its fellow rows.
    blocks: list[tuple[dict[int, tuple[int, int, int]], list[tuple[str, str | None, list[str]]]]] = []
    i = 0
    while i < len(rows):
        row = rows[i]
        day_labels = _parse_header_row(row)
        if day_labels is None:
            i += 1
            continue

        saw_block = True
        j = i + 1
        block_rows: list[tuple[str, str | None, list[str]]] = []
        while j < len(rows):
            cells = rows[j]
            name_cell = _normalize_whitespace(cells[0]) if cells else ""
            rest = [_normalize_whitespace(c) for c in cells[1:]]

            # Blank / all-placeholder separator, or the next week, ends the block.
            if not name_cell and not any(rest):
                break
            if name_cell == "Ā" or (not name_cell and any(c == "Ā" for c in rest)):
                break
            if _parse_header_row(cells) is not None:
                break
            if not name_cell:
                j += 1
                continue

            # Fellow name + optional rotation in parentheses.
            paren = name_cell.find("(")
            if paren != -1:
                fellow_name = _normalize_whitespace(name_cell[:paren])
                close = name_cell.rfind(")")
                rotation = _normalize_whitespace(name_cell[paren + 1:close if close > paren else len(name_cell)]) or None
            else:
                fellow_name = name_cell
                rotation = None
            if not fellow_name:
                j += 1
                continue

            if fellow_name not in fellows:
                fellows.append(fellow_name)

            block_rows.append((fellow_name, rotation, rest))
            j += 1

        blocks.append((day_labels, block_rows))
        i = j

    if not saw_block:
        raise ValueError(_NOTHING_FOUND)

    # Pass 2: resolve every week's dates together so a December→January wrap
    # that spans multiple weekly blocks rolls the year forward correctly.
    all_labels, header_starts = [], set()
    for labels, _ in blocks:
        header_starts.add(len(all_labels))
        all_labels += labels.values()
    all_dates = iter(_resolve_years(all_labels, today, header_starts))
    seen: set[tuple] = set()
    repeated_rows = 0
    for labels, block_rows in blocks:
        dates = {column: next(all_dates) for column in labels}
        for fellow_name, rotation, rest in block_rows:
            repeats = False
            for column, day_date in dates.items():
                am, pm = _split_assignment(rest[column] if column < len(rest) else "")
                if am is None and pm is None:
                    continue
                entry = (day_date, fellow_name, rotation, am, pm)
                if entry in seen:
                    repeats = True
                    continue
                seen.add(entry)
                entries.append({
                    "date": day_date.isoformat(),
                    "fellow_name": fellow_name,
                    "rotation": rotation,
                    "am": am,
                    "pm": pm,
                })
            repeated_rows += repeats

    if len(fellows) > MAX_PEOPLE:
        raise ValueError(f"A schedule may name at most {MAX_PEOPLE} people")
    if not entries:
        raise ValueError(_NOTHING_FOUND)

    entry_dates = sorted({e["date"] for e in entries})
    start = date.fromisoformat(entry_dates[0])
    end = date.fromisoformat(entry_dates[-1])
    years = sorted({d.year for d in (start, end)})

    return {
        "month_label": _build_month_label(start, end),
        "years": years,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "fellows": fellows,
        "entries": entries,
        "repeated_rows": repeated_rows,
    }


def sample_csv(today: date | None = None) -> str:
    """A small file to start from: the week of ``today`` and the next one.

    Two people share a rotation, one day has a morning and an afternoon, and one
    person has a day without anything.
    """
    today = today or clock.today()
    monday = today - timedelta(days=today.weekday())
    weeks = [
        [("Ada Quill (GI Consults)", ["Consults", "Consults", "Consults / Clinic", "Consults", "Consults"]),
         ("Cy Tern (GI Consults)", ["Consults", "Consults / Clinic", "Consults", "Consults", "Consults"]),
         ("Bo Wren (Endoscopy)", ["Endoscopy", "Endoscopy", "Endoscopy", "Clinic / Endoscopy", ""])],
        [("Ada Quill (Endoscopy)", ["Endoscopy", "Endoscopy", "Clinic / Endoscopy", "Endoscopy", "Endoscopy"]),
         ("Cy Tern (GI Consults)", ["Consults", "Consults / Clinic", "Consults", "Consults", "Consults"]),
         ("Bo Wren (Vacation)", ["Vacation"] * 5)],
    ]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for number, people in enumerate(weeks):
        days = [monday + timedelta(days=7 * number + offset) for offset in range(5)]
        if number:
            writer.writerow([""] * 6)
        writer.writerow(["Name", *(f"{WEEKDAYS[day.weekday()].title()} "
                                   f"{_MONTH_FULL_NAMES[day.month - 1][:3]} {day.day}" for day in days)])
        for name, cells in people:
            writer.writerow([name, *cells])
    return buffer.getvalue()
