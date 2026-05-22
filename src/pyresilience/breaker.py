"""Circuit breaker with both gradual (failure-count) and immediate (.trip()) open paths.

Designed for LLM-provider failure modes:
- Most 5xx / network errors should count toward the threshold and open the
  breaker after N consecutive failures.
- A few specific errors (HTTP 529 Overloaded, 503, gateway timeouts) should
  open the breaker IMMEDIATELY without waiting for the threshold — retrying
  in the same window just stalls; the right move is to route to a fallback
  provider and let the breaker auto-reset.

Auto-reset: after `reset_after` seconds of being open, the next `.allow()`
call closes the breaker and resets the failure count, so a brief outage
doesn't permanently sideline the provider.
"""
from __future__ import annotations
import time


class CircuitBreaker:
    """Simple async-safe-ish circuit breaker.

    `record_failure()` increments the count; the breaker opens once the
    count crosses `open_after`. `trip()` bypasses the count and opens
    immediately — use it for errors where you KNOW the right action is to
    fail over (HTTP 529, 503, gateway timeouts) rather than retry.

    Not thread-safe across threads, but safe under single-threaded asyncio
    (which is the common case for HTTP-bound work).
    """

    def __init__(self, name: str, open_after: int = 4, reset_after: float = 60.0):
        self.name = name
        self._open_after = open_after
        self._reset_after = reset_after
        self._failures = 0
        self._opened_at = 0.0
        self.is_open = False
        self.last_error: str = ""

    def record_failure(self, err: str = "") -> None:
        """Count a failure. Opens the breaker once the count reaches the threshold."""
        self._failures += 1
        if err:
            self.last_error = err
        if self._failures >= self._open_after:
            self.is_open = True
            self._opened_at = time.time()

    def record_success(self) -> None:
        """Reset failure count and close the breaker."""
        self._failures = 0
        self.is_open = False
        self.last_error = ""

    def trip(self, err: str = "") -> None:
        """Open the breaker immediately, bypassing the failure-count threshold.

        Use for hard transient failures (HTTP 529 Overloaded, 503 Service
        Unavailable, gateway timeouts) where retrying in the same window
        wastes latency but the issue should clear within `reset_after`.
        The breaker auto-resets, so a brief outage doesn't permanently
        sideline the provider.
        """
        self._failures = self._open_after
        self.is_open = True
        self._opened_at = time.time()
        if err:
            self.last_error = err

    def allow(self) -> bool:
        """True if a call may proceed. Auto-resets the breaker when the
        reset window has elapsed."""
        if not self.is_open:
            return True
        if time.time() - self._opened_at > self._reset_after:
            self.is_open = False
            self._failures = 0
            return True
        return False
