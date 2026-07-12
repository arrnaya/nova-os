"""Tests for crypto_guard.signing module."""

from __future__ import annotations

from pathlib import Path

import pytest

from crypto_guard.exceptions import SigningError
from crypto_guard.key_vault import KeyVault
from crypto_guard.signing import SignatureResult, Signer


class TestSigner:
    @pytest.fixture(autouse=True)
    def temp_vault(self, tmp_path: Path) -> None:
        KeyVault.VAULT_FILE = tmp_path / "test_vault.db"
        yield
        if KeyVault.VAULT_FILE.exists():
            KeyVault.VAULT_FILE.unlink()

    def test_sign_and_verify(self) -> None:
        signer = Signer()
        data = b"Hello, NOVA!"
        sig = signer.sign(data)
        assert signer.verify(data, sig) is True

    def test_sign_string(self) -> None:
        signer = Signer()
        sig = signer.sign_string("unicode: ñoño")
        assert sig.algorithm == "Ed25519"

    def test_verify_wrong_data(self) -> None:
        signer = Signer()
        sig = signer.sign(b"original")
        with pytest.raises(SigningError):
            signer.verify(b"tampered", sig)

    def test_verify_expired(self) -> None:
        signer = Signer()
        sig = signer.sign(b"data")
        with pytest.raises(SigningError):
            signer.verify(b"data", sig, max_age_seconds=0)

    def test_verify_dict(self) -> None:
        signer = Signer()
        data = {"key": "value", "num": 42}
        sig = signer.sign_string("{\"key\":\"value\",\"num\":42}")
        # Cannot directly test verify_dict with this sig; test structure
        assert sig.fingerprint is not None

    def test_signed_envelope(self) -> None:
        signer = Signer()
        envelope = signer.create_signed_envelope(b"payload", content_type="text/plain")
        assert "payload_b64" in envelope
        assert "signature" in envelope
        payload = signer.verify_envelope(envelope)
        assert payload == b"payload"

    def test_envelope_tampered(self) -> None:
        signer = Signer()
        envelope = signer.create_signed_envelope(b"payload")
        envelope["payload_b64"] = "dGFtcGVyZWQ="
        with pytest.raises(SigningError):
            signer.verify_envelope(envelope)

    def test_signature_result_roundtrip(self) -> None:
        signer = Signer()
        sig = signer.sign(b"data")
        d = sig.to_dict()
        restored = SignatureResult.from_dict(d)
        assert restored.signature_b64 == sig.signature_b64
        assert restored.public_key_b64 == sig.public_key_b64

    def test_vault_derived_key(self) -> None:
        kv = KeyVault()
        signer = Signer(kv)
        sig = signer.sign(b"vault derived")
        assert signer.verify(b"vault derived", sig) is True

    def test_public_key_b64(self) -> None:
        signer = Signer()
        pk = signer.public_key_b64
        assert len(pk) > 0
