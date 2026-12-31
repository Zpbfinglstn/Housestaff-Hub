"""In-process request counting per client (the app runs as one worker)."""

import threading
import time
from collections import deque


class SlidingWindow:
    """At most ``limit`` calls per client in any ``window`` seconds."""

    # Anybody can reach the calendar feed, so what is remembered is bounded.
    MAX_CLIENTS = 10_000

    def __init__(self, limit: int, window: float) -> None:
        self.limit = limit
        self.window = window
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, client: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if client not in self._hits and len(self._hits) >= self.MAX_CLIENTS:
                self._hits = {
                    who: seen for who, seen in self._hits.items() if now - seen[-1] < self.window
                }
                if len(self._hits) >= self.MAX_CLIENTS:
                    return False
            hits = self._hits.setdefault(client, deque())
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
