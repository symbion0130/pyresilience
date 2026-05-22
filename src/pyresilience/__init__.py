"""pyresilience — async resilience primitives sized for LLM provider failure modes.

Public API:
  CircuitBreaker — failure-count breaker with .trip() for hard transient errors
  RateLimiter    — per-key rolling-window limiter
  retry_async    — exponential-backoff retry with breaker awareness
"""
from .breaker import CircuitBreaker
from .rate_limit import RateLimiter
from .retry import retry_async, NonRetryable

__version__ = "0.1.0"
__all__ = ["CircuitBreaker", "RateLimiter", "retry_async", "NonRetryable"]
