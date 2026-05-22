"""Tests for pyresilience.

Run: `python -m pytest tests/ -q`
"""
import asyncio
import time
import pytest

from pyresilience import CircuitBreaker, RateLimiter, retry_async, NonRetryable


# ----- CircuitBreaker -------------------------------------------------------

def test_breaker_opens_after_threshold():
    cb = CircuitBreaker("t", open_after=3)
    assert cb.allow()
    cb.record_failure("e1")
    cb.record_failure("e2")
    assert cb.allow()  # still under threshold
    cb.record_failure("e3")
    assert not cb.allow()
    assert cb.is_open
    assert cb.last_error == "e3"


def test_breaker_trip_opens_immediately():
    cb = CircuitBreaker("t", open_after=10)
    cb.trip("529 Overloaded")
    assert cb.is_open
    assert not cb.allow()


def test_breaker_auto_resets_after_window():
    cb = CircuitBreaker("t", open_after=1, reset_after=0.05)
    cb.record_failure()
    assert not cb.allow()
    time.sleep(0.1)
    assert cb.allow()  # window elapsed → closed
    assert not cb.is_open


def test_record_success_resets_count():
    cb = CircuitBreaker("t", open_after=3)
    cb.record_failure()
    cb.record_failure()
    cb.record_success()
    cb.record_failure()
    cb.record_failure()
    assert cb.allow()  # count reset, still under threshold


# ----- RateLimiter ----------------------------------------------------------

def test_rate_limiter_under_limit():
    rl = RateLimiter(rpm=5)
    for _ in range(5):
        assert rl.allow("k1")
    assert not rl.allow("k1")


def test_rate_limiter_independent_keys():
    rl = RateLimiter(rpm=2)
    assert rl.allow("a")
    assert rl.allow("a")
    assert not rl.allow("a")
    # different key still has budget
    assert rl.allow("b")
    assert rl.allow("b")
    assert not rl.allow("b")


# ----- retry_async ----------------------------------------------------------

@pytest.mark.asyncio
async def test_retry_succeeds_on_first_try():
    async def fn(): return 42
    assert await retry_async(fn) == 42


@pytest.mark.asyncio
async def test_retry_retries_then_succeeds():
    calls = {"n": 0}
    async def fn():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("transient")
        return "ok"
    out = await retry_async(fn, retries=3, backoff=1.0)
    assert out == "ok"
    assert calls["n"] == 3


@pytest.mark.asyncio
async def test_retry_does_not_retry_401():
    calls = {"n": 0}
    async def fn():
        calls["n"] += 1
        raise RuntimeError("HTTP 401: bad key")
    with pytest.raises(RuntimeError, match="401"):
        await retry_async(fn, retries=3, backoff=1.0)
    assert calls["n"] == 1  # no retries


@pytest.mark.asyncio
async def test_retry_trips_breaker_on_529():
    cb = CircuitBreaker("t", open_after=10)
    async def fn():
        raise RuntimeError("HTTP 529: overloaded")
    with pytest.raises(RuntimeError):
        await retry_async(fn, breaker=cb, retries=3, backoff=1.0)
    assert cb.is_open  # tripped despite open_after=10


@pytest.mark.asyncio
async def test_retry_refuses_when_breaker_open():
    cb = CircuitBreaker("t", open_after=1, reset_after=60)
    cb.trip("upstream down")
    async def fn(): return "never reached"
    with pytest.raises(RuntimeError, match="Circuit open"):
        await retry_async(fn, breaker=cb)


@pytest.mark.asyncio
async def test_nonretryable_passes_through():
    async def fn():
        raise NonRetryable("don't retry this")
    with pytest.raises(NonRetryable):
        await retry_async(fn, retries=3, backoff=1.0)
