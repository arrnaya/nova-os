"""Tests for crypto_guard.hash_engine module."""

from __future__ import annotations

import pytest

from crypto_guard.hash_engine import HashEngine, PasswordVerifier


class TestHashEngine:
    def test_hash_password(self) -> None:
        engine = HashEngine()
        verifier = engine.hash_password("my_secure_password_12345")
        assert isinstance(verifier, PasswordVerifier)
        assert verifier.version == 19
        assert verifier.time_cost >= 3

    def test_verify_password_correct(self) -> None:
        engine = HashEngine()
        verifier = engine.hash_password("correct_horse_battery_staple")
        assert engine.verify_password("correct_horse_battery_staple", verifier) is True

    def test_verify_password_wrong(self) -> None:
        engine = HashEngine()
        verifier = engine.hash_password("correct_horse_battery_staple")
        assert engine.verify_password("wrong_password", verifier) is False

    def test_needs_rehash(self) -> None:
        engine = HashEngine(time_cost=5, memory_cost=65536)
        old_verifier = PasswordVerifier.from_dict({
            "hash": "dGVzdA==",
            "salt": "c2FsdA==",
            "version": 19,
            "time_cost": 3,
            "memory_cost": 65536,
            "parallelism": 4,
        })
        assert engine.needs_rehash(old_verifier) is True

    def test_blake2b(self) -> None:
        digest = HashEngine.blake2b(b"hello")
        assert len(digest) == 64

    def test_blake2b_with_key(self) -> None:
        key = b"my_mac_key_1234567890123456789012"
        digest = HashEngine.blake2b(b"hello", key=key)
        assert len(digest) == 64

    def test_sha3_512(self) -> None:
        digest = HashEngine.sha3_512(b"hello")
        assert len(digest) == 64

    def test_hmac_sha256(self) -> None:
        mac = HashEngine.hmac_sha256(b"key", b"message")
        assert len(mac) == 32

    def test_hmac_sha512(self) -> None:
        mac = HashEngine.hmac_sha512(b"key", b"message")
        assert len(mac) == 64

    def test_pbkdf2(self) -> None:
        key = HashEngine.pbkdf2(b"password", b"salt", iterations=1000)
        assert len(key) == 32

    def test_fingerprint(self) -> None:
        fp = HashEngine.fingerprint(b"test data")
        assert ":" in fp
        assert len(fp.split(":")) == 16

    def test_derive_key_from_password(self) -> None:
        key, salt = HashEngine.derive_key_from_password("password123")
        assert len(key) == 32
        assert len(salt) == 32

    def test_password_verifier_roundtrip(self) -> None:
        engine = HashEngine()
        v = engine.hash_password("test")
        d = v.to_dict()
        v2 = PasswordVerifier.from_dict(d)
        assert v2.hash_b64 == v.hash_b64
        assert v2.salt_b64 == v.salt_b64
