"""Async retry-with-exponential-backoff that's aware of a CircuitBreaker
and knows which HTTP errors are worth retrying.

The default retry policy:
- 4xx non-transient errors (400/401/403/404) → don't retry, count as
  a hard failure, surface the exception.
- 529 Overloaded / 503 Service Unavailable / "overloaded" in message →
  trip the breaker immediately, don't retry, surface the exception so
  the caller can route to a fallback.
- Anything else → record_failure, sleep `backoff ** attempt`, retry up
  to `retries` times.

This shape is the one that actually saves money on LLM-provider calls:
- Don't burn retry budget on a bad API key (401).
- Don't burn the next ~10s on a capacity error that won't clear in that
  window; let the breaker open and fail fast for the rest of the burst.
- Do retry on genuine transient errors with exponential backoff.
"""
from __future__ import annotations
import asyncio
from typing import Awaitable, Callable, Optional, TypeVar

from .breaker import CircuitBreaker

T = TypeVar("T")


class NonRetryable(Exception):
    """Raise from inside the wrapped fn to signal 'do not retry, just surface'."""


# HTTP status codes (as substrings ` <code>:`) we never retry. Match the
# Anthropic / OpenAI client convention of including ` 401:` etc. in the
# exception string so a substring check is reliable.
_NON_RETRYABLE_CODES = (" 400:", " 401:", " 403:", " 404:")
# Errors that should TRIP the breaker (not just count a failure).
_TRIP_TOKENS = (" 529:", " 503:", "overloaded")


async def retry_async(
    fn: Callable[[], Awaitable[T]],
    *,
    breaker: Optional[CircuitBreaker] = None,
    retries: int = 2,
    backoff: float = 1.5,
) -> T:
    """Call `fn` with retry + breaker semantics.

    Args:
        fn: an async no-arg callable returning the value (wrap your real
            call with a closure: `lambda: client.get(url)`).
        breaker: optional CircuitBreaker. When provided, the call short-
            circuits if the breaker is open, and success/failure are
            recorded on it.
        retries: max retries AFTER the first attempt (default 2 = up to
            3 total tries).
        backoff: base for exponential delay (default 1.5 → 1.0s, 1.5s,
            2.25s between attempts).

    Raises:
        RuntimeError: breaker was open at call time.
        NonRetryable: caller-signaled "don't retry."
        The last underlying exception if all retries fail.
    """
    if breaker is not None and not breaker.allow():
        raise RuntimeError(f"Circuit open: {breaker.name}")

    last: Optional[BaseException] = None
    for i in range(retries + 1):
        try:
            r = await fn()
            if breaker is not None:
                breaker.record_success()
            return r
        except NonRetryable as e:
            if breaker is not None:
                breaker.record_failure(str(e))
            raise
        except Exception as e:
            last = e
            msg = str(e)
            msg_low = msg.lower()

            if any(code in msg for code in _NON_RETRYABLE_CODES):
                if breaker is not None:
                    breaker.record_failure(msg)
                break

            if any(token in msg_low if token == "overloaded" else token in msg
                   for token in _TRIP_TOKENS):
                if breaker is not None:
                    breaker.trip(msg)
                break

            if breaker is not None:
                breaker.record_failure(msg)
            if i < retries:
                await asyncio.sleep(backoff ** i)

    assert last is not None
    raise last
