"""Update manifest models and validation.

Defines Pydantic models for cryptographically signed update manifests.
Manifests are Ed25519-signed JSON descriptors that specify update metadata,
package URLs, expected hashes, and dependency constraints.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, Field, field_validator, model_validator

logger = logging.getLogger("nova_core.upgrade.manifest")


class UpdateChannel(str, Enum):
    """Release channel for update filtering."""

    STABLE = "stable"
    BETA = "beta"
    DEV = "dev"
    NIGHTLY = "nightly"


class HashAlgorithm(str, Enum):
    """Supported hash algorithms for package verification."""

    SHA256 = "sha256"
    SHA384 = "sha384"
    SHA512 = "sha512"
    BLAKE2B = "blake2b"


class PackageEntry(BaseModel):
    """A single package file within an update manifest."""

    name: str = Field(..., description="Package filename")
    url: str = Field(..., description="HTTPS download URL")
    size: int = Field(..., ge=1, description="Expected file size in bytes")
    hash_alg: HashAlgorithm = Field(default=HashAlgorithm.SHA256, description="Hash algorithm")
    hash_value: str = Field(..., min_length=32, description="Hex-encoded file hash")
    install_path: str = Field(..., description="Relative install path within NOVA home")
    executable: bool = Field(default=False, description="Whether file should be executable")
    restart_required: bool = Field(default=False, description="Whether service restart needed")

    @field_validator("url")
    @classmethod
    def _validate_https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("Package URLs must use HTTPS")
        return value

    @field_validator("hash_value")
    @classmethod
    def _validate_hash_hex(cls, value: str) -> str:
        try:
            int(value, 16)
        except ValueError as exc:
            raise ValueError("Hash value must be valid hexadecimal") from exc
        return value.lower()


class DependencyConstraint(BaseModel):
    """Dependency version constraint for compatibility checking."""

    package: str = Field(..., description="Dependency package name")
    min_version: str | None = Field(default=None, description="Minimum required version")
    max_version: str | None = Field(default=None, description="Maximum allowed version")
    exact_version: str | None = Field(default=None, description="Exact required version")

    @model_validator(mode="after")
    def _validate_constraint(self) -> DependencyConstraint:
        if not any([self.min_version, self.max_version, self.exact_version]):
            raise ValueError("At least one version constraint must be specified")
        return self


class UpdateManifest(BaseModel):
    """Cryptographically signed update manifest.

    This model represents a complete update descriptor that has been signed
    by NOVA OS release infrastructure. Every field is validated at parse time,
    and the signature is verified separately via `SignatureVerifier`.
    """

    # Manifest metadata
    manifest_version: int = Field(default=1, ge=1, le=1, description="Manifest schema version")
    id: str = Field(..., min_length=8, description="Unique update identifier (UUID)")
    version: str = Field(..., pattern=r"^\d+\.\d+\.\d+(-[a-zA-Z0-9.]+)?$", description="Semantic version")
    channel: UpdateChannel = Field(default=UpdateChannel.STABLE, description="Release channel")
    release_date: datetime = Field(..., description="Release timestamp (ISO 8601)")
    expires_at: datetime | None = Field(default=None, description="Manifest expiration timestamp")

    # Update metadata
    title: str = Field(..., min_length=1, max_length=256, description="Human-readable update title")
    description: str = Field(default="", max_length=4096, description="Update description / changelog")
    severity: str = Field(default="normal", pattern=r"^(critical|security|normal|minor)$")
    reboot_required: bool = Field(default=False, description="Whether full system reboot required")

    # Source and target
    source_version: str = Field(..., description="Minimum installed version for this update")
    target_version: str = Field(..., description="Version after update is applied")

    # Packages
    packages: list[PackageEntry] = Field(default_factory=list, description="Package files to download")
    total_size: int = Field(default=0, ge=0, description="Total download size in bytes")

    # Dependencies
    dependencies: list[DependencyConstraint] = Field(default_factory=list, description="System dependencies")
    conflicts: list[str] = Field(default_factory=list, description="Conflicting package names")

    # Rollback
    rollback_manifest_url: str | None = Field(default=None, description="URL to previous version manifest")
    rollback_deadline: datetime | None = Field(default=None, description="Auto-rollback deadline if unhealthy")

    # Signature (detached — verified separately)
    signature: str = Field(..., min_length=64, description="Base64-encoded Ed25519 signature")
    public_key_id: str = Field(..., description="Identifier of the signing key used")

    @field_validator("packages")
    @classmethod
    def _validate_packages_non_empty(cls, value: list[PackageEntry]) -> list[PackageEntry]:
        if not value:
            raise ValueError("At least one package must be specified")
        return value

    @model_validator(mode="after")
    def _validate_versions(self) -> UpdateManifest:
        if self.source_version >= self.target_version:
            raise ValueError("target_version must be greater than source_version")
        return self

    @model_validator(mode="after")
    def _validate_total_size(self) -> UpdateManifest:
        calculated = sum(p.size for p in self.packages)
        if self.total_size != calculated:
            raise ValueError(f"total_size mismatch: expected {calculated}, got {self.total_size}")
        return self

    @model_validator(mode="after")
    def _validate_expiration(self) -> UpdateManifest:
        if self.expires_at and self.expires_at <= self.release_date:
            raise ValueError("expires_at must be after release_date")
        return self

    @property
    def is_expired(self) -> bool:
        """Check if the manifest has passed its expiration date."""
        if self.expires_at is None:
            return False
        return datetime.now(self.expires_at.tzinfo or None) > self.expires_at

    def canonical_json(self) -> str:
        """Return canonical JSON representation for signature verification.

        The signature covers all manifest fields EXCEPT the signature itself.
        This ensures the manifest is tamper-evident.

        Returns:
            Compact, sorted JSON string with no extra whitespace.
        """
        # Build a dict excluding the signature field
        data = self.model_dump(exclude={"signature"}, mode="json")
        # Use sort_keys for deterministic output
        return json.dumps(data, sort_keys=True, separators=(",", ":"))

    def compute_digest(self) -> bytes:
        """Compute SHA-256 digest of the canonical JSON representation.

        Returns:
            32-byte digest for signature verification.
        """
        return hashlib.sha256(self.canonical_json().encode("utf-8")).digest()

    @classmethod
    def from_file(cls, path: Path) -> UpdateManifest:
        """Parse and validate a manifest from a local JSON file.

        Args:
            path: Path to the JSON manifest file.

        Returns:
            Validated UpdateManifest instance.

        Raises:
            ValueError: If the file is invalid or cannot be parsed.
            FileNotFoundError: If the file does not exist.
        """
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls.model_validate(data)

    def to_file(self, path: Path) -> None:
        """Serialize the manifest to a local JSON file.

        Args:
            path: Destination path for the JSON file.
        """
        path.write_text(
            self.model_dump_json(indent=2),
            encoding="utf-8",
        )

    def package_by_name(self, name: str) -> PackageEntry | None:
        """Look up a package entry by name.

        Args:
            name: Package filename to search for.

        Returns:
            Matching PackageEntry or None.
        """
        for pkg in self.packages:
            if pkg.name == name:
                return pkg
        return None
