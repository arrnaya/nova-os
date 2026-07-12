"""Tests for nova_core.upgrade.manifest module."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from nova_core.upgrade.manifest import (
    DependencyConstraint,
    HashAlgorithm,
    PackageEntry,
    UpdateChannel,
    UpdateManifest,
)


class TestPackageEntry:
    """Tests for PackageEntry model."""

    def test_valid_package(self) -> None:
        pkg = PackageEntry(
            name="nova-core-0.2.0.tar.gz",
            url="https://releases.nova-os.io/v0.2.0/nova-core-0.2.0.tar.gz",
            size=1024000,
            hash_alg=HashAlgorithm.SHA256,
            hash_value="a" * 64,
            install_path="nova-core",
        )
        assert pkg.name == "nova-core-0.2.0.tar.gz"
        assert pkg.executable is False

    def test_url_must_be_https(self) -> None:
        with pytest.raises(ValidationError, match="HTTPS"):
            PackageEntry(
                name="test.tar.gz",
                url="http://insecure.example.com/test.tar.gz",
                size=100,
                hash_value="a" * 64,
                install_path=".",
            )

    def test_hash_must_be_hex(self) -> None:
        with pytest.raises(ValidationError, match="(?i)hexadecimal"):
            PackageEntry(
                name="test.tar.gz",
                url="https://example.com/test.tar.gz",
                size=100,
                hash_value="gggggggggggggggggggggggggggggggggggggggggggggggggggggggggggggggg",
                install_path=".",
            )


class TestDependencyConstraint:
    """Tests for DependencyConstraint model."""

    def test_valid_constraint(self) -> None:
        dep = DependencyConstraint(package="python", min_version="3.12.0")
        assert dep.package == "python"

    def test_at_least_one_constraint(self) -> None:
        with pytest.raises(ValidationError, match="version constraint"):
            DependencyConstraint(package="python")


class TestUpdateManifest:
    """Tests for UpdateManifest model."""

    @pytest.fixture
    def valid_manifest_data(self) -> dict:
        return {
            "id": "upd-123e4567-e89b-12d3-a456-426614174000",
            "version": "0.2.0",
            "channel": "stable",
            "release_date": datetime.now(timezone.utc).isoformat(),
            "title": "NOVA OS 0.2.0",
            "description": "Security and performance improvements",
            "severity": "normal",
            "source_version": "0.1.0",
            "target_version": "0.2.0",
            "total_size": 1024000,
            "packages": [
                {
                    "name": "nova-core-0.2.0.tar.gz",
                    "url": "https://releases.nova-os.io/v0.2.0/nova-core-0.2.0.tar.gz",
                    "size": 1024000,
                    "hash_value": "a" * 64,
                    "install_path": "nova-core",
                }
            ],
            "signature": "a" * 128,
            "public_key_id": "nova-release-2026",
        }

    def test_valid_manifest(self, valid_manifest_data: dict) -> None:
        manifest = UpdateManifest.model_validate(valid_manifest_data)
        assert manifest.version == "0.2.0"
        assert manifest.channel == UpdateChannel.STABLE
        assert len(manifest.packages) == 1

    def test_version_order_validation(self, valid_manifest_data: dict) -> None:
        valid_manifest_data["source_version"] = "0.3.0"
        with pytest.raises(ValidationError, match="target_version"):
            UpdateManifest.model_validate(valid_manifest_data)

    def test_total_size_mismatch(self, valid_manifest_data: dict) -> None:
        valid_manifest_data["total_size"] = 999999
        with pytest.raises(ValidationError, match="total_size mismatch"):
            UpdateManifest.model_validate(valid_manifest_data)

    def test_expired_manifest(self, valid_manifest_data: dict) -> None:
        now = datetime.now(timezone.utc)
        valid_manifest_data["release_date"] = (now - timedelta(days=2)).isoformat()
        valid_manifest_data["expires_at"] = (now - timedelta(days=1)).isoformat()
        manifest = UpdateManifest.model_validate(valid_manifest_data)
        assert manifest.is_expired is True

    def test_non_expired_manifest(self, valid_manifest_data: dict) -> None:
        manifest = UpdateManifest.model_validate(valid_manifest_data)
        assert manifest.is_expired is False

    def test_empty_packages_rejected(self, valid_manifest_data: dict) -> None:
        valid_manifest_data["packages"] = []
        with pytest.raises(ValidationError, match="(?i)at least one package"):
            UpdateManifest.model_validate(valid_manifest_data)

    def test_canonical_json_excludes_signature(self, valid_manifest_data: dict) -> None:
        manifest = UpdateManifest.model_validate(valid_manifest_data)
        canonical = manifest.canonical_json()
        data = json.loads(canonical)
        assert "signature" not in data
        assert data["version"] == "0.2.0"

    def test_digest_matches_sha256(self, valid_manifest_data: dict) -> None:
        manifest = UpdateManifest.model_validate(valid_manifest_data)
        digest = manifest.compute_digest()
        expected = hashlib.sha256(manifest.canonical_json().encode()).digest()
        assert digest == expected

    def test_package_by_name(self, valid_manifest_data: dict) -> None:
        manifest = UpdateManifest.model_validate(valid_manifest_data)
        found = manifest.package_by_name("nova-core-0.2.0.tar.gz")
        assert found is not None
        assert found.size == 1024000

        not_found = manifest.package_by_name("nonexistent")
        assert not_found is None

    def test_manifest_serialization_roundtrip(self, tmp_path: Path, valid_manifest_data: dict) -> None:
        manifest = UpdateManifest.model_validate(valid_manifest_data)
        path = tmp_path / "manifest.json"
        manifest.to_file(path)
        restored = UpdateManifest.from_file(path)
        assert restored.id == manifest.id
        assert restored.version == manifest.version
