"""Tests for nova_core.upgrade.crypto module."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
from pathlib import Path

import pytest

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False

from nova_core.upgrade.crypto import (
    HashMismatch,
    HashVerifier,
    SignatureInvalid,
    SignatureVerifier,
    TrustAnchorError,
    VerificationError,
)

# Skip all tests if cryptography is not available
pytestmark = pytest.mark.skipif(not HAS_CRYPTO, reason="cryptography library not installed")


class TestHashVerifier:
    """Tests for HashVerifier class."""

    def test_sha256_verification_success(self, tmp_path: Path) -> None:
        content = b"hello nova os"
        expected = hashlib.sha256(content).hexdigest()
        path = tmp_path / "test.txt"
        path.write_bytes(content)

        result = HashVerifier.verify_file(path, expected, "sha256")
        assert result.algorithm == "sha256"
        assert result.computed == expected

    def test_sha256_verification_failure(self, tmp_path: Path) -> None:
        content = b"hello nova os"
        path = tmp_path / "test.txt"
        path.write_bytes(content)

        with pytest.raises(HashMismatch):
            HashVerifier.verify_file(path, "a" * 64, "sha256")

    def test_streaming_verification(self) -> None:
        verifier = HashVerifier("sha256")
        verifier.update(b"hello ")
        verifier.update(b"world")
        expected = hashlib.sha256(b"hello world").hexdigest()
        result = verifier.verify(expected)
        assert result.computed == expected

    def test_unsupported_algorithm(self) -> None:
        with pytest.raises(ValueError, match="Unsupported"):
            HashVerifier("md5")


class TestSignatureVerifier:
    """Tests for SignatureVerifier class."""

    @pytest.fixture
    def signer(self) -> tuple[str, str, str]:
        """Return (key_id, private_key_b64, public_key_b64)."""
        private_key = Ed25519PrivateKey.generate()
        public_key = private_key.public_key()
        pub_bytes = public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )

        return (
            "test-key-1",
            "",  # private not needed as b64 for these tests
            base64.b64encode(pub_bytes).decode(),
        )

    @pytest.fixture
    def verifier(self, signer: tuple, tmp_path: Path) -> SignatureVerifier:
        key_id, _, pub_b64 = signer
        v = SignatureVerifier(trust_store_path=tmp_path / "trust.json")
        v.add_trusted_key(key_id, pub_b64)
        return v

    def test_add_and_revoke_key(self, tmp_path: Path) -> None:
        private_key = Ed25519PrivateKey.generate()
        public_key = private_key.public_key()
        pub_bytes = public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )

        pub_b64 = base64.b64encode(pub_bytes).decode()

        v = SignatureVerifier(trust_store_path=tmp_path / "trust.json")
        v.add_trusted_key("my-key", pub_b64)
        assert "my-key" in v.trusted_key_ids

        v.revoke_key("my-key")
        assert "my-key" not in v.trusted_key_ids

    def test_revoke_unknown_key_raises(self, tmp_path: Path) -> None:
        v = SignatureVerifier(trust_store_path=tmp_path / "trust.json")
        with pytest.raises(KeyError):
            v.revoke_key("nonexistent")

    def test_verify_manifest_success(self, verifier: SignatureVerifier, signer: tuple) -> None:
        key_id, _, _ = signer
        private_key = Ed25519PrivateKey.generate()
        # Replace the key in verifier with one we can sign with
        public_key = private_key.public_key()
        pub_bytes = public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )

        pub_b64 = base64.b64encode(pub_bytes).decode()

        # Create a fresh verifier with our signing key
        v = SignatureVerifier()
        v._keys = {key_id: public_key}

        # Build a minimal manifest
        from nova_core.upgrade.manifest import UpdateManifest
        manifest = UpdateManifest(
            id="test-id-123",
            version="0.2.0",
            release_date="2026-07-12T00:00:00+00:00",
            title="Test",
            source_version="0.1.0",
            target_version="0.2.0",
            total_size=100,
            packages=[
                {
                    "name": "test.tar.gz",
                    "url": "https://example.com/test.tar.gz",
                    "size": 100,
                    "hash_value": "a" * 64,
                    "install_path": ".",
                }
            ],
            signature="a" * 128,  # placeholder
            public_key_id=key_id,
        )

        # Sign the manifest
        digest = manifest.compute_digest()
        signature = private_key.sign(digest)
        manifest = manifest.model_copy(update={"signature": base64.b64encode(signature).decode()})

        # Should not raise
        v.verify_manifest(manifest)

    def test_verify_manifest_bad_signature(self, verifier: SignatureVerifier, signer: tuple) -> None:
        key_id = signer[0]
        from nova_core.upgrade.manifest import UpdateManifest
        manifest = UpdateManifest(
            id="test-id-123",
            version="0.2.0",
            release_date="2026-07-12T00:00:00+00:00",
            title="Test",
            source_version="0.1.0",
            target_version="0.2.0",
            total_size=100,
            packages=[
                {
                    "name": "test.tar.gz",
                    "url": "https://example.com/test.tar.gz",
                    "size": 100,
                    "hash_value": "a" * 64,
                    "install_path": ".",
                }
            ],
            signature=base64.b64encode(b"invalid" * 10).decode(),
            public_key_id=key_id,
        )

        with pytest.raises(SignatureInvalid):
            verifier.verify_manifest(manifest)

    def test_unknown_key_raises_trust_anchor_error(self) -> None:
        v = SignatureVerifier()
        from nova_core.upgrade.manifest import UpdateManifest
        manifest = UpdateManifest(
            id="test-id-123",
            version="0.2.0",
            release_date="2026-07-12T00:00:00+00:00",
            title="Test",
            source_version="0.1.0",
            target_version="0.2.0",
            total_size=100,
            packages=[
                {
                    "name": "test.tar.gz",
                    "url": "https://example.com/test.tar.gz",
                    "size": 100,
                    "hash_value": "a" * 64,
                    "install_path": ".",
                }
            ],
            signature="a" * 128,
            public_key_id="unknown-key",
        )

        with pytest.raises(TrustAnchorError):
            v.verify_manifest(manifest)
