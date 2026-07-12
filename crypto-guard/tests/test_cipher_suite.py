"""Tests for crypto_guard.cipher_suite module."""

from __future__ import annotations

import pytest

from crypto_guard.cipher_suite import CipherSuite, EncryptedPayload
from crypto_guard.exceptions import DecryptionError, PolicyViolationError


class TestCipherSuite:
    def test_generate_master_key(self) -> None:
        key = CipherSuite.generate_master_key()
        assert len(key) == 32

    def test_init_bad_key_size(self) -> None:
        with pytest.raises(PolicyViolationError):
            CipherSuite(b"short")

    def test_encrypt_decrypt(self) -> None:
        key = CipherSuite.generate_master_key()
        cs = CipherSuite(key)
        plaintext = b"Hello, NOVA OS!"
        payload = cs.encrypt(plaintext)
        assert isinstance(payload, EncryptedPayload)
        decrypted = cs.decrypt(payload)
        assert decrypted == plaintext

    def test_encrypt_decrypt_with_aad(self) -> None:
        key = CipherSuite.generate_master_key()
        cs = CipherSuite(key)
        plaintext = b"secret data"
        aad = b"context-info"
        payload = cs.encrypt(plaintext, associated_data=aad)
        decrypted = cs.decrypt(payload, associated_data=aad)
        assert decrypted == plaintext

    def test_decrypt_wrong_aad(self) -> None:
        key = CipherSuite.generate_master_key()
        cs = CipherSuite(key)
        payload = cs.encrypt(b"data", associated_data=b"correct")
        with pytest.raises(DecryptionError):
            cs.decrypt(payload, associated_data=b"wrong")

    def test_decrypt_tampered_hmac(self) -> None:
        key = CipherSuite.generate_master_key()
        cs = CipherSuite(key)
        payload = cs.encrypt(b"data")
        # Tamper with outer ciphertext
        tampered = EncryptedPayload(
            version=payload.version,
            flags=payload.flags,
            inner_nonce=payload.inner_nonce,
            inner_ciphertext=payload.inner_ciphertext,
            outer_nonce=payload.outer_nonce,
            outer_ciphertext=b"\x00" * len(payload.outer_ciphertext),
            payload_hmac=payload.payload_hmac,
        )
        with pytest.raises(DecryptionError):
            cs.decrypt(tampered)

    def test_encrypt_string(self) -> None:
        key = CipherSuite.generate_master_key()
        cs = CipherSuite(key)
        payload = cs.encrypt_string("unicode: ñoño 🚀")
        decrypted = cs.decrypt_string(payload)
        assert decrypted == "unicode: ñoño 🚀"

    def test_payload_serialization(self) -> None:
        key = CipherSuite.generate_master_key()
        cs = CipherSuite(key)
        payload = cs.encrypt(b"test")
        serialized = payload.serialize()
        restored = EncryptedPayload.deserialize(serialized)
        assert restored.version == payload.version
        assert restored.outer_nonce == payload.outer_nonce
        decrypted = cs.decrypt(restored)
        assert decrypted == b"test"

    def test_payload_base64_roundtrip(self) -> None:
        key = CipherSuite.generate_master_key()
        cs = CipherSuite(key)
        payload = cs.encrypt(b"base64 test")
        b64 = payload.to_base64()
        restored = EncryptedPayload.from_base64(b64)
        assert cs.decrypt(restored) == b"base64 test"

    def test_oversized_plaintext(self) -> None:
        key = CipherSuite.generate_master_key()
        cs = CipherSuite(key)
        huge = b"x" * (64 * 1024 * 1024 + 1)
        with pytest.raises(PolicyViolationError):
            cs.encrypt(huge)
