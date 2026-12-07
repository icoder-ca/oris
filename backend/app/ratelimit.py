"""Small in-process sliding-window rate limiter.

Per machine, not shared: it is a guard against bursts, not an exact quota.
Exact quotas (feedback per day) are enforced in the store.
"""

from __future__ import annotations

import time
from collections import deque
from typing import Callable

MAX_KEYS = 50_000


class RateLimiter:
    def __init__(
        self, limit: int, window_seconds: float, monotonic: Callable[[], float] = time.monotonic
    ) -> None:
        self.limit = limit
        self.window = window_seconds
        self._mono = monotonic
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        now = self._mono()
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= MAX_KEYS:
                self._prune(now)
            hits = self._hits[key] = deque()
        cutoff = now - self.window
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True

    def _prune(self, now: float) -> None:
        cutoff = now - self.window
        for key in [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]:
            del self._hits[key]
        if len(self._hits) >= MAX_KEYS:  # still full: drop everything rather than grow
            self._hits.clear()
