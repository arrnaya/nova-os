"""Tests for crypto_guard.secure_random module."""

from __future__ import annotations

import pytest

from crypto_guard.exceptions import PolicyViolationError
from crypto_guard.secure_random import SecureRandom, random_bytes, random_hex


class TestSecureRandom:
    def test_bytes_length(self) -> None:
        rng = SecureRandom()
        data = rng.bytes(32)
        assert len(data) == 32

    def test_bytes_different_each_call(self) -> None:
        rng = SecureRandom()
        a = rng.bytes(32)
        b = rng.bytes(32)
        assert a != b

    def test_bytes_invalid_size(self) -> None:
        rng = SecureRandom()
        with pytest.raises(PolicyViolationError):
            rng.bytes(0)
        with pytest.raises(PolicyViolationError):
            rng.bytes(-1)

    def test_hex(self) -> None:
        rng = SecureRandom()
        h = rng.hex(16)
        assert len(h) == 32
        assert all(c in "0123456789abcdef" for c in h)

    def test_base64(self) -> None:
        rng = SecureRandom()
        b = rng.base64(32)
        # URL-safe base64
        assert all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in b)

    def test_int_in_range(self) -> None:
        rng = SecureRandom()
        for _ in range(100):
            v = rng.int_in_range(10, 20)
            assert 10 <= v < 20

    def test_int_in_range_invalid(self) -> None:
        rng = SecureRandom()
        with pytest.raises(PolicyViolationError):
            rng.int_in_range(5, 5)

    def test_shuffle(self) -> None:
        rng = SecureRandom()
        original = list(range(50))
        shuffled = rng.shuffle(original)
        assert set(shuffled) == set(original)
        assert len(shuffled) == len(original)

    def test_nonce(self) -> None:
        rng = SecureRandom()
        nonce = rng.nonce(24)
        assert len(nonce) == 24

    def test_generate_key(self) -> None:
        rng = SecureRandom()
        key = rng.generate_key(32)
        assert len(key) == 32
        assert len(set(key)) > 4  # basic entropy check

    def test_generate_key_too_small(self) -> None:
        rng = SecureRandom()
        with pytest.raises(PolicyViolationError):
            rng.generate_key(8)

    def test_token(self) -> None:
        rng = SecureRandom()
        tok = rng.token(256)
        assert len(tok) > 20

    def test_seeded_hmac(self) -> None:
        rng = SecureRandom()
        key = b"test-key"
        ctx = b"test-context"
        out1 = rng.seeded_hmac(key, ctx, 32)
        out2 = rng.seeded_hmac(key, ctx, 32)
        assert out1 == out2
        assert len(out1) == 32

    def test_seeded_hmac_long_output(self) -> None:
        rng = SecureRandom()
        out = rng.seeded_hmac(b"k", b"c", 64)
        assert len(out) == 64


class TestModuleFunctions:
    def test_random_bytes(self) -> None:
        data = random_bytes(16)
        assert len(data) == 16

    def test_random_hex(self) -> None:
        h = random_hex(16)
        assert len(h) == 32
