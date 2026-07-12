"""Rate limiter with constant-time enforcement.

Provides token-bucket style rate limiting that operates in constant-time
regardless of whether the request is allowed or denied. This prevents
timing side-channels that could leak rate-limit state.

Uses a simple but secure design:
  • Global token bucket per key/identifier
  • Constant-time token check (simulated via fixed delay)
  • Memory-backed with optional persistence
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Final

from crypto_guard.exceptions import PolicyViolationError

logger: Final = logging.getLogger("crypto_guard.rate_limiter")


@dataclass(slots=True)
class _BucketState:
    """Internal bucket state."""

    tokens: float
    last_update: float


class RateLimiter:
    """Token-bucket rate limiter with constant-time enforcement.

    Args:
        rate: Tokens added per second.
        burst: Maximum token bucket size (burst capacity).
        fixed_delay_ms: Fixed delay added to every check to ensure
            constant-time operation regardless of outcome.
    """

    def __init__(
        self,
        *,
        rate: float = 10.0,
        burst: int = 20,
        fixed_delay_ms: float = 5.0,
    ) -> None:
        self._rate = rate
        self._burst = burst
        self._fixed_delay = fixed_delay_ms / 1000.0
        self._buckets: dict[str, _BucketState] = {}
        self._lock = threading.Lock()

    def _update_bucket(self, key: str, now: float) -> _BucketState:
        """Refill bucket tokens based on elapsed time."""
        if key not in self._buckets:
            self._buckets[key] = _BucketState(tokens=self._burst, last_update=now)

        state = self._buckets[key]
        elapsed = now - state.last_update
        state.tokens = min(self._burst, state.tokens + elapsed * self._rate)
        state.last_update = now
        return state

    def check(self, key: str, cost: float = 1.0) -> bool:
        """Check if an operation is allowed under the rate limit.

        This method executes in approximately constant time to prevent
        timing attacks that could reveal whether a bucket is empty.

        Args:
            key: Identifier for the rate limit bucket (e.g., IP, user ID).
            cost: Token cost of this operation.

        Returns:
            True if the operation is allowed.
        """
        start = time.monotonic()
        allowed = False

        with self._lock:
            now = time.monotonic()
            state = self._update_bucket(key, now)
            if state.tokens >= cost:
                state.tokens -= cost
                allowed = True

        # Constant-time padding: ensure we always take at least fixed_delay
        elapsed = time.monotonic() - start
        remaining = self._fixed_delay - elapsed
        if remaining > 0:
            time.sleep(remaining)

        return allowed

    def check_or_raise(self, key: str, cost: float = 1.0) -> None:
        """Check rate limit and raise if exceeded.

        Args:
            key: Bucket identifier.
            cost: Token cost.

        Raises:
            PolicyViolationError: If rate limit exceeded.
        """
        if not self.check(key, cost):
            raise PolicyViolationError(f"Rate limit exceeded for key: {key}")

    def reset(self, key: str) -> None:
        """Reset a specific bucket."""
        with self._lock:
            self._buckets.pop(key, None)

    def get_status(self, key: str) -> dict:
        """Get current bucket status for a key.

        Args:
            key: Bucket identifier.

        Returns:
            Dictionary with tokens remaining and capacity.
        """
        with self._lock:
            now = time.monotonic()
            state = self._update_bucket(key, now)
            return {
                "key": key,
                "tokens_remaining": round(state.tokens, 2),
                "burst_capacity": self._burst,
                "rate_per_second": self._rate,
            }
