"""
Unit tests for the NOVA OS ISO remaster engine.

Run with: python -m pytest tests/test_iso_remaster.py -v
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Ensure iso-builder is on path
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from iso_remaster import BuildConfig, BuildStage, ISORemasterEngine


class TestBuildConfig:
    def test_default_values(self, tmp_path: Path) -> None:
        cfg = BuildConfig(
            base_iso=tmp_path / "base.iso",
            output_iso=tmp_path / "out.iso",
        )
        assert cfg.version == "1.0.0"
        assert cfg.arch == "amd64"
        assert cfg.ubuntu_codename == "resolute"
        assert cfg.nvidia_version == "570"
        assert cfg.cuda_version == "12-4"

    def test_path_resolution(self, tmp_path: Path) -> None:
        cfg = BuildConfig(
            base_iso=tmp_path / "base.iso",
            output_iso=tmp_path / "out.iso",
        )
        assert cfg.base_iso.is_absolute()
        assert cfg.output_iso.is_absolute()


class TestBuildStage:
    def test_duration_calculation(self) -> None:
        stage = BuildStage(name="test", description="test desc")
        stage.start_time = 1000.0
        stage.end_time = 1050.5
        assert stage.duration == 50.5

    def test_pending_duration(self) -> None:
        stage = BuildStage(name="test", description="test desc")
        assert stage.duration == 0.0


class TestISORemasterEngine:
    @pytest.fixture
    def engine(self, tmp_path: Path) -> ISORemasterEngine:
        cfg = BuildConfig(
            base_iso=tmp_path / "base.iso",
            output_iso=tmp_path / "out.iso",
            build_dir=tmp_path / "build",
        )
        return ISORemasterEngine(cfg)

    def test_setup_paths(self, engine: ISORemasterEngine) -> None:
        bd = engine.config.build_dir
        assert (bd / "iso").exists()
        assert (bd / "squashfs").exists()
        assert (bd / "overlay").exists()
        assert (bd / "cache").exists()
        assert (bd / "logs").exists()

    def test_write_report(self, engine: ISORemasterEngine) -> None:
        engine.stages = [
            BuildStage(name="validate", description="d1", status="success"),
            BuildStage(name="extract", description="d2", status="failed", error="boom"),
        ]
        engine.stages[0].start_time = 0.0
        engine.stages[0].end_time = 1.0
        engine._write_report()

        report_path = engine.report_path
        assert report_path.exists()

        data = json.loads(report_path.read_text())
        assert data["nova_os_version"] == engine.config.version
        assert data["ubuntu_codename"] == "resolute"
        assert len(data["stages"]) == 2
        assert data["stages"][0]["status"] == "success"
        assert data["stages"][1]["status"] == "failed"
        assert data["stages"][1]["error"] == "boom"

    def test_report_fields(self, engine: ISORemasterEngine) -> None:
        engine._write_report()
        data = json.loads(engine.report_path.read_text())
        assert "base_iso" in data
        assert "output_iso" in data
        assert "build_timestamp" in data
        assert "stages" in data


class TestManifestGeneration:
    def test_generate_manifest(self, tmp_path: Path) -> None:
        """Test that manifest generation runs without error on a mock chroot."""
        # Create a fake dpkg-query binary in a mock chroot
        chroot = tmp_path / "mock_chroot"
        bin_dir = chroot / "usr/bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "dpkg-query").write_text("#!/bin/sh\necho 'testpkg 1.0'\n")
        (bin_dir / "dpkg-query").chmod(0o755)

        # Need to mock the chroot command since we're not actually in a chroot
        with patch("iso_remaster.ISORemasterEngine._run") as mock_run:
            mock_run.return_value = MagicMock(stdout="testpkg 1.0\n", returncode=0)
            cfg = BuildConfig(base_iso=tmp_path / "b.iso", output_iso=tmp_path / "o.iso")
            engine = ISORemasterEngine(cfg)
            manifest_path = tmp_path / "manifest.txt"
            engine._generate_manifest(manifest_path)
            mock_run.assert_called_once()


class TestChecksumGeneration:
    def test_md5_generation(self, tmp_path: Path) -> None:
        iso_dir = tmp_path / "iso"
        iso_dir.mkdir()
        (iso_dir / "testfile.txt").write_text("hello world")

        with patch("iso_remaster.ISORemasterEngine._run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="5eb63bbbe01eeed093cb22bb8f5acdc3  testfile.txt\n",
                returncode=0
            )
            cfg = BuildConfig(base_iso=tmp_path / "b.iso", output_iso=tmp_path / "o.iso")
            engine = ISORemasterEngine(cfg)
            engine._generate_md5sums(iso_dir)
            mock_run.assert_called_once()


class TestCLI:
    def test_help_exits_zero(self) -> None:
        with pytest.raises(SystemExit) as exc_info:
            from iso_remaster import main
            main(["--help"])
        assert exc_info.value.code == 0

    def test_missing_required_args(self) -> None:
        with pytest.raises(SystemExit) as exc_info:
            from iso_remaster import main
            main([])
        assert exc_info.value.code == 2
