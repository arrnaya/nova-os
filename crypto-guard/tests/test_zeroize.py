"""Tests for crypto_guard.zeroize module."""

from __future__ import annotations

import pytest

from crypto_guard.zeroize import SecureBuffer, secure_zeroize


class TestSecureBuffer:
    def test_allocate(self) -> None:
        buf = SecureBuffer(64)
        assert len(buf) == 64

    def test_read_write(self) -> None:
        buf = SecureBuffer(8)
        buf[0] = 0x41
        assert buf[0] == 0x41

    def test_as_bytes(self) -> None:
        buf = SecureBuffer(4)
        buf[0] = 0x01
        buf[1] = 0x02
        b = buf.as_bytes()
        assert b[:2] == b"\x01\x02"

    def test_zeroize(self) -> None:
        buf = SecureBuffer(8)
        for i in range(8):
            buf[i] = 0xFF
        buf.zeroize()
        for i in range(8):
            assert buf[i] == 0x00


class TestSecureZeroize:
    def test_bytearray(self) -> None:
        arr = bytearray(b"sensitive")
        secure_zeroize(arr)
        assert all(b == 0 for b in arr)

    def test_none(self) -> None:
        secure_zeroize(None)  # should not raise

    def test_memoryview(self) -> None:
        arr = bytearray(b"secret123")
        mv = memoryview(arr)
        secure_zeroize(mv)
        assert all(b == 0 for b in arr)

    def test_unsupported_type(self) -> None:
        secure_zeroize(42)  # should not raise, logs warning
