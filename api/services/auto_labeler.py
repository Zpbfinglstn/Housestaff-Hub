"""Labels for new articles: from the AI provider, else by keywords."""

import json
import logging
import re
import threading
import time

from services import ai_client, ai_config
from services.ai_client import AiConfig, AiError
from services.audit import current_actor_role
from services.caller import FELLOW
from services.specialty_sets import mentions
from services.throttle import SlidingWindow

logger = logging.getLogger(__name__)

# Saving an article waits for its labels, so not for long.
_LONGEST_WAIT = 30
_SYSTEM = ("You classify medical articles for a journal club. "
           "Always respond with only a valid JSON array.")


class AutoLabeler:
    """Asks the AI provider; falls back to keyword matching when AI Assist is
    off or the provider fails."""

    _request_time = 0.0
    # A slow provider must not tie up the app: one request at a time, and
    # whoever finds it busy gets keyword labels instead of waiting.
    _busy = threading.Lock()
    # Every change of a title asks for labels, and each request may cost money.
    limit = SlidingWindow(limit=100, window=3600)
    # The trainee password is widely known, so all trainees share this one as well.
    trainee_limit = SlidingWindow(limit=200, window=24 * 3600)

    def __init__(self, config: AiConfig | None = None):
        self._config = config

    def label_article(self, title: str, abstract: str, available_labels: list[str]) -> list[str]:
        """Return a list of label names that apply to this article."""
        if self._config and available_labels and self._busy.acquire(blocking=False):
            try:
                if self._may_ask():
                    return self._ask_provider(title, abstract, available_labels)
            except AiError as error:
                logger.warning("AI labels failed, using keywords: %s", error)
            except (ValueError, RecursionError):
                logger.warning("AI labels were not usable, using keywords")
            finally:
                self._busy.release()

        return self._keyword_match(title, abstract, available_labels)

    def _may_ask(self) -> bool:
        if current_actor_role.get() == FELLOW and not self.trainee_limit.allow("everybody"):
            return False
        return self.limit.allow("everybody")

    def _ask_provider(self, title: str, abstract: str, labels: list[str]) -> list[str]:
        elapsed = time.time() - AutoLabeler._request_time
        if 0 <= elapsed < self._config.min_interval:
            time.sleep(self._config.min_interval - elapsed)

        prompt = f"""Given an article title and abstract, select ALL applicable labels from the following list.
Return ONLY a JSON array of matching label names — nothing else.

Available labels:
{json.dumps(labels, indent=2)}

Article title: {title}
Abstract: {abstract}

Respond with only a JSON array, e.g. {json.dumps(labels[:2])}"""

        AutoLabeler._request_time = time.time()
        answer = ai_client.complete(
            self._config, _SYSTEM, prompt,
            timeout=min(self._config.timeout_seconds, _LONGEST_WAIT))
        match = re.search(r"\[.*\]", answer.text, re.DOTALL)
        if not match:
            raise ValueError("no list in the answer")
        # Only labels that exist, spelled as they are here.
        known = {label.lower(): label for label in labels}
        found = [known.get(name.strip().lower()) for name in json.loads(match.group())
                 if isinstance(name, str)]
        return list(dict.fromkeys(filter(None, found)))

    @staticmethod
    def _keyword_match(title: str, abstract: str, available_labels: list[str]) -> list[str]:
        """Fallback: the keywords in ``data_specialties/``, for labels that exist."""
        text = f"{title} {abstract}".lower()
        return [label for label in available_labels if mentions(label, text)]


def auto_label_article(db, article) -> list[str]:
    """
    Convenience function: label an article and persist results.
    Returns the list of matched label names.
    Respects the ``ai_labeling_enabled`` setting.
    """
    from crud import labels as crud_labels
    from crud import settings as crud_settings
    from models import Label

    if not crud_settings.get_value(db, "ai_labeling_enabled"):
        return []

    all_labels = crud_labels.list_labels(db)
    label_names = [l.name for l in all_labels if l.name not in ("Recommended", "Required")]

    article_id, title, abstract = article.id, article.title, article.abstract
    config = ai_config.active(db)
    db.commit()  # hold no database connection while waiting for the provider

    labeler = AutoLabeler(config)
    matched_names = labeler.label_article(title, abstract, label_names)

    # Persist labels
    for name in matched_names:
        label = db.query(Label).filter(Label.name == name).first()
        if label:
            crud_labels.add_label_to_article(db, article_id, label.id, source="ai")

    return matched_names
