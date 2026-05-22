"""Per-key rolling-window rate limiter.

In-process only — no Redis, no shared state across workers. Good for
single-process services and for limiting your own outbound calls.
"""
from __future__ import annotations
import time
from collections import defaultdict
from typing import Dict, List


class RateLimiter:
    """Allow up to `rpm` calls per key per rolling 60-second window.

    Keys are caller-defined — typical patterns:
      key = client_ip
      key = f"{client_ip}|{user_id}"
      key = api_token

    O(rpm) per .allow() call (it filters the per-key deque). Fine for
    rpm <= a few thousand.
    """

    def __init__(self, rpm: int):
        self.rpm = rpm
        self._hits: Dict[str, List[float]] = defaultdict(list)

    def allow(self, key: str) -> bool:
        """True if the call is under the limit for this key. False = rate-limited.

        Side effect on True: records this call's timestamp toward the
        next allow() check.
        """
        now = time.time()
        self._hits[key] = [h for h in self._hits[key] if now - h < 60.0]
        if len(self._hits[key]) >= self.rpm:
            return False
        self._hits[key].append(now)
        return True
