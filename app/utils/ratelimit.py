from __future__ import annotations

import time
from collections import deque
from typing import Deque, Dict


class SlidingWindowRateLimiter:
    """Simple per-key sliding window limiter (in-memory, per-process)."""

    def __init__(self, max_events: int, window_seconds: int):
        self.max_events = int(max_events)
        self.window = float(window_seconds)
        self._buckets: Dict[str, Deque[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.time()
        dq = self._buckets.get(key)
        if dq is None:
            dq = deque()
            self._buckets[key] = dq
        # drop old
        cutoff = now - self.window
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= self.max_events:
            return False
        dq.append(now)
        return True

