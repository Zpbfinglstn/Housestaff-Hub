"""Keep feed tokens and search text out of logs (spec: phase 5).

The public calendar feed is addressed by ``/api/feed/<token>.ics``, and
uvicorn's access log prints the request path. This logging filter rewrites
any such path to ``/api/feed/[redacted].ics`` before the record is emitted,
so the plaintext token never reaches a log line. Install on the
``uvicorn.access`` logger at app creation; the filter is idempotent.

Query strings are dropped as well: they hold what people typed into a search
box, and the app cannot erase a log.
"""

import logging
import re

# Whatever follows /api/feed/, also when the suffix is mistyped or missing.
_FEED_PATH = re.compile(r"(/api/feed/)(?!(?:token|status)(?:[\s?]|$))[^\s?]+?(\.ics)?(?=[\s?]|$)")
# The ticket of a backup download, though it works only once.
_BACKUP_PATH = re.compile(r"(/api/settings/backup/)[^\s?]+")
_QUERY = re.compile(r"\?\S*")


def redact(text: str) -> str:
    """Replace the token in any feed path found in ``text``, and any query."""
    text = _FEED_PATH.sub(lambda m: f"{m[1]}[redacted]{m[2] or ''}", text)
    text = _BACKUP_PATH.sub(r"\1[redacted]", text)
    return _QUERY.sub("?[redacted]", text)


class FeedTokenRedactor(logging.Filter):
    """Redact feed tokens from a log record's message and string arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                redact(arg) if isinstance(arg, str) else arg for arg in record.args
            )
        elif isinstance(record.args, dict):
            record.args = {
                key: redact(value) if isinstance(value, str) else value
                for key, value in record.args.items()
            }
        return True


def install() -> None:
    """Attach the redactor to uvicorn's access logger (idempotently)."""
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, FeedTokenRedactor) for item in logger.filters):
        logger.addFilter(FeedTokenRedactor())