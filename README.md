# pyresilience

Async resilience primitives sized for LLM provider failure modes.

Three small, focused classes:

- **`CircuitBreaker`** — failure-count breaker with a separate `.trip()` for hard transient errors (HTTP 529, 503, gateway timeouts) that auto-resets after a configurable window.
- **`RateLimiter`** — per-key rolling-window limiter, in-process.
- **`retry_async`** — async retry-with-exponential-backoff that knows the difference between "retry this" (transient 5xx) and "don't bother" (401, 529).

## Why this and not just `tenacity` / `circuitbreaker`

Most circuit-breaker libraries treat all errors the same: count failures, open the breaker after N. That model is wrong for LLM-provider calls, where one specific error — **HTTP 529 Overloaded** from Anthropic, or 503 from most providers — is a hard signal that "the next 30 seconds of calls to this provider will fail too." Counting it as one failure of N wastes ~10s of retry budget on a turn that's already doomed.

`pyresilience.CircuitBreaker` separates the two cases:

```python
cb = CircuitBreaker("anthropic", open_after=4, reset_after=60.0)

# Normal transient error — count it.
cb.record_failure("connection reset")

# Hard signal: don't burn retry budget, open immediately.
cb.trip("HTTP 529 Overloaded")
```

`retry_async` applies the same distinction automatically based on the error message:

```python
from pyresilience import CircuitBreaker, retry_async

cb = CircuitBreaker("anthropic")

async def call_llm():
    return await client.messages.create(...)

# - 529 / 503 / "overloaded" → cb.trip(), raise immediately (no retries)
# - 400/401/403/404         → don't retry, raise immediately
# - everything else         → exponential backoff up to `retries` times
response = await retry_async(call_llm, breaker=cb, retries=2, backoff=1.5)
```

When `cb.allow()` returns False (breaker open), `retry_async` raises `RuntimeError("Circuit open: anthropic")` without making the call — your caller can route to a fallback provider.

## Install

```bash
pip install pyresilience
```

Pure Python, no dependencies, supports Python 3.9+.

## API

```python
from pyresilience import CircuitBreaker, RateLimiter, retry_async, NonRetryable

# CircuitBreaker
cb = CircuitBreaker(name, open_after=4, reset_after=60.0)
cb.allow()                # bool: may a call proceed?
cb.record_failure(err)    # count a normal failure
cb.record_success()       # reset count, close breaker
cb.trip(err)              # open immediately (for 529/503 etc.)
cb.is_open                # bool
cb.last_error             # str

# RateLimiter
rl = RateLimiter(rpm=120)
rl.allow("user@host")     # bool

# retry_async
async def fn(): ...
await retry_async(fn, breaker=cb, retries=2, backoff=1.5)

# Inside fn, raise NonRetryable for "don't retry this, just bubble up":
raise NonRetryable("user cancelled")
```

## Auto-reset semantics

A tripped breaker is closed automatically the next time `.allow()` is called after `reset_after` seconds have elapsed — there's no background task or timer. This means:

- A single 529 sidelines the provider for ~60 seconds, not forever.
- The 61st second's call resets the breaker and tries again. If it fails again, the breaker re-trips.
- No threads, no timers, no async tasks to clean up.

## Tests

```bash
pip install -e ".[test]"
pytest -q
```

## License

MIT.
