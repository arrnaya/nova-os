"""Tests for nova_integration.security module."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from nova_integration.security import (
    SAFE_DIR_MODE,
    SAFE_FILE_MODE,
    check_file_permissions,
    compute_integrity,
    ensure_safe_dir,
    ensure_safe_file,
    harden_file,
    mask_secret,
    resolve_safe_path,
    verify_integrity,
)


class TestResolveSafePath:
    def test_valid_relative_path(self, tmp_path: Path) -> None:
        result = resolve_safe_path(tmp_path, "subdir/file.txt")
        assert result == tmp_path / "subdir" / "file.txt"

    def test_rejects_traversal(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="traversal"):
            resolve_safe_path(tmp_path, "../outside.txt")

    def test_rejects_absolute_path(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="Absolute"):
            resolve_safe_path(tmp_path, "/etc/passwd")

    def test_rejects_too_long(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="length"):
            resolve_safe_path(tmp_path, "a" * 5000)


class TestEnsureSafeDir:
    def test_creates_with_restrictive_permissions(self, tmp_path: Path) -> None:
        target = tmp_path / "nova" / "secure"
        result = ensure_safe_dir(target)
        assert result.exists()
        mode = stat.S_IMODE(result.stat().st_mode)
        assert mode == SAFE_DIR_MODE


class TestEnsureSafeFile:
    def test_prepares_file(self, tmp_path: Path) -> None:
        target = tmp_path / "config.txt"
        result = ensure_safe_file(target)
        assert result.parent.exists()
        mode = stat.S_IMODE(result.parent.stat().st_mode)
        assert mode == SAFE_DIR_MODE


class TestMaskSecret:
    def test_masks_nested_dict(self) -> None:
        data = {
            "api_key": "secret123",
            "public": "visible",
            "nested": {"password": "hunter2", "token": "abc"},
            "list": [{"secret_key": "x"}, {"ok": "y"}],
        }
        result = mask_secret(data)
        assert result["api_key"] == "***MASKED***"
        assert result["public"] == "visible"
        assert result["nested"]["password"] == "***MASKED***"
        assert result["list"][0]["secret_key"] == "***MASKED***"
        assert result["list"][1]["ok"] == "y"

    def test_leaves_primitives(self) -> None:
        assert mask_secret(42) == 42
        assert mask_secret("hello") == "hello"


class TestIntegrity:
    def test_roundtrip(self) -> None:
        payload = b"test payload"
        tag = compute_integrity(payload)
        assert verify_integrity(payload, tag) is True

    def test_tampered_payload_fails(self) -> None:
        payload = b"test payload"
        tag = compute_integrity(payload)
        assert verify_integrity(b"tampered", tag) is False


class TestCheckFilePermissions:
    def test_permissive_file_detected(self, tmp_path: Path) -> None:
        bad_file = tmp_path / "bad.txt"
        bad_file.write_text("data")
        os.chmod(bad_file, 0o644)
        assert check_file_permissions(bad_file) is False

    def test_restrictive_file_passes(self, tmp_path: Path) -> None:
        good_file = tmp_path / "good.txt"
        good_file.write_text("data")
        os.chmod(good_file, SAFE_FILE_MODE)
        assert check_file_permissions(good_file) is True


class TestHardenFile:
    def test_fixes_permissions(self, tmp_path: Path) -> None:
        file_path = tmp_path / "test.txt"
        file_path.write_text("data")
        os.chmod(file_path, 0o644)
        harden_file(file_path)
        mode = stat.S_IMODE(file_path.stat().st_mode)
        assert mode == SAFE_FILE_MODE
