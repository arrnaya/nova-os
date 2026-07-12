"""Tests for crypto_guard.rate_limiter module."""

from __future__ import annotations

import pytest

from crypto_guard.exceptions import PolicyViolationError
from crypto_guard.rate_limiter import RateLimiter


class TestRateLimiter:
    def test_allow_within_rate(self) -> None:
        rl = RateLimiter(rate=100, burst=10)
        assert rl.check("user1") is True
        assert rl.check("user1") is True

    def test_deny_when_exhausted(self) -> None:
        rl = RateLimiter(rate=0.1, burst=1)
        assert rl.check("user2") is True
        # Should be denied immediately (rate very low)
        assert rl.check("user2") is False

    def test_different_keys_independent(self) -> None:
        rl = RateLimiter(rate=0.1, burst=1)
        assert rl.check("a") is True
        assert rl.check("b") is True

    def test_check_or_raise(self) -> None:
        rl = RateLimiter(rate=0.1, burst=1)
        rl.check_or_raise("user3")  # should not raise
        with pytest.raises(PolicyViolationError):
            rl.check_or_raise("user3")

    def test_reset(self) -> None:
        rl = RateLimiter(rate=0.1, burst=1)
        assert rl.check("user4") is True
        rl.reset("user4")
        assert rl.check("user4") is True

    def test_get_status(self) -> None:
        rl = RateLimiter(rate=10, burst=5)
        rl.check("user5")
        status = rl.get_status("user5")
        assert status["key"] == "user5"
        assert status["burst_capacity"] == 5

    def test_constant_time_approximation(self) -> None:
        # This is a weak test; we just verify check() returns within reasonable time
        rl = RateLimiter(rate=1000, burst=1000, fixed_delay_ms=10)
        import time
        start = time.monotonic()
        rl.check("fast")
        elapsed = time.monotonic() - start
        assert elapsed >= 0.005  # at least some delay
