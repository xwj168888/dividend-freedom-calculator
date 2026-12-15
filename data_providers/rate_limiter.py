"""Thread-safe Token Bucket rate limiter and exponential backoff retry utilities."""

from __future__ import annotations

import functools
import logging
import threading
import time
from typing import Callable, TypeVar

logger = logging.getLogger(__name__)
F = TypeVar("F", bound=Callable)


class TokenBucketRateLimiter:
    """Thread-safe token bucket limiter for API rate control."""

    def __init__(self, calls_per_minute: float = 60.0, burst: int = 5) -> None:
        if calls_per_minute <= 0:
            raise ValueError("calls_per_minute must be positive")
        self.calls_per_minute = float(calls_per_minute)
        self.rate_per_second = self.calls_per_minute / 60.0
        self.capacity = max(1.0, float(burst))
        self.tokens = self.capacity
        self.last_refill = time.monotonic()
        self._lock = threading.Lock()

    def acquire(self, tokens: float = 1.0) -> float:
        """Block until requested tokens are available. Returns total wait time in seconds."""
        waited = 0.0
        while True:
            with self._lock:
                now = time.monotonic()
                elapsed = max(0.0, now - self.last_refill)
                self.tokens = min(self.capacity, self.tokens + elapsed * self.rate_per_second)
                self.last_refill = now
                if self.tokens >= tokens:
                    self.tokens -= tokens
                    return waited
                deficit = tokens - self.tokens
                sleep_seconds = deficit / self.rate_per_second
            sleep_chunk = min(max(sleep_seconds, 0.02), 5.0)
            time.sleep(sleep_chunk)
            waited += sleep_chunk


RATE_LIMIT_KEYWORDS = (
    "每分钟最多访问",
    "抱歉，您每分钟",
    "访问过于频繁",
    "frequent",
    "rate limit",
    "too many requests",
    "429",
    "timeout",
    "timed out",
    "connection",
    "remotedisconnected",
    "chunkedencodingerror",
)

QUOTA_MINUTE_KEYWORDS = (
    "每分钟最多访问",
    "抱歉，您每分钟",
    "too many requests",
    "429",
)


def retry_on_rate_limit(
    max_retries: int = 4,
    base_delay: float = 2.0,
    quota_cooldown: float = 20.0,
) -> Callable[[F], F]:
    """Decorator retrying transient network and API rate-limit errors with backoff."""

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            attempt = 0
            while True:
                try:
                    return func(*args, **kwargs)
                except Exception as exc:
                    attempt += 1
                    msg = str(exc).lower()
                    is_retryable = any(kw in msg for kw in RATE_LIMIT_KEYWORDS)
                    if not is_retryable or attempt > max_retries:
                        raise
                    if any(kw in msg for kw in QUOTA_MINUTE_KEYWORDS):
                        delay = quota_cooldown * attempt
                    else:
                        delay = base_delay * (2 ** (attempt - 1))
                    delay = min(delay, 65.0)
                    logger.warning(
                        "Retryable error in %s (attempt %d/%d): %s. Sleeping %.1fs",
                        func.__name__,
                        attempt,
                        max_retries,
                        exc,
                        delay,
                    )
                    time.sleep(delay)

        return wrapper  # type: ignore[return-value]

    return decorator
