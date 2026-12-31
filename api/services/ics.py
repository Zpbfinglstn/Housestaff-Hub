"""Minimal RFC 5545 iCalendar builder (spec: phase 5, the .ics feed).

Only what the feed may carry: dates/times, shift type names, fellow names,
event titles and locations. No notes, no free text beyond those fields.

Rules implemented: CRLF line endings, folding at 75 octets per physical line
(continuation lines start with one space, multi-byte characters are never
split), and escaping of ``\\``, ``,`` ``, ``;`` and newlines in text values.
"""

from datetime import date, datetime, time, timedelta


def escape_text(value: str) -> str:
    """Escape a TEXT value per RFC 5545 3.3.11 (backslash first)."""
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def fold(line: str) -> list[str]:
    """Fold one logical line into physical lines of at most 75 octets."""
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return [line]
    out = []
    pos = 0
    first = True
    while pos < len(encoded):
        # Continuation lines carry a leading space, so 74 octets of content.
        limit = 75 if first else 74
        end = min(pos + limit, len(encoded))
        # Never split a multi-byte character: back off to a lead byte.
        while end < len(encoded) and (encoded[end] & 0xC0) == 0x80:
            end -= 1
        out.append(("" if first else " ") + encoded[pos:end].decode("utf-8"))
        pos = end
        first = False
    return out


def _dtstamp(now: datetime | None = None) -> str:
    return (now or datetime.utcnow()).strftime("%Y%m%dT%H%M%SZ")


def build_ics(items: list[dict], now: datetime | None = None) -> str:
    """Render ``items`` as a VCALENDAR string.

    Each item: ``uid``, ``day`` (date), ``start_time`` (time or None →
    all-day ``DTSTART;VALUE=DATE``), ``summary``, optional ``location``.
    UIDs are supplied by the caller and must be stable across calls.
    """
    stamp = _dtstamp(now)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Housestaff Hub//Call and Events//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for item in items:
        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{item['uid']}")
        lines.append(f"DTSTAMP:{stamp}")
        day: date = item["day"]
        start_time: time | None = item.get("start_time")
        if start_time is None:
            lines.append(f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}")
        else:
            lines.append(
                "DTSTART:" + day.strftime("%Y%m%d") + "T" + start_time.strftime("%H%M%S")
            )
        lines.append("SUMMARY:" + escape_text(item["summary"]))
        if item.get("location"):
            lines.append("LOCATION:" + escape_text(item["location"]))
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")

    physical: list[str] = []
    for line in lines:
        physical.extend(fold(line))
    return "\r\n".join(physical) + "\r\n"


def unfold(text: str) -> list[str]:
    """Inverse of folding (used by tests to inspect a feed)."""
    lines = []
    for raw in text.split("\r\n"):
        if raw.startswith(" ") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines