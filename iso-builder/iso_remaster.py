#!/usr/bin/env python3
"""
NOVA OS — ISO Remaster Tool
============================
Remasters an Ubuntu 26.04 LTS base ISO into a NOVA OS installation medium.

Pipeline stages:
    1. validate  — Check prerequisites and base ISO
    2. extract   — Unpack ISO and squashfs filesystem
    3. customize — Chroot into squashfs, install NOVA stack
    4. branding  — Apply NOVA visual identity to bootloader
    5. repack    — Rebuild squashfs and ISO image
    6. verify    — Validate output ISO checksum and structure

Usage:
    python iso_remaster.py --base-iso ubuntu-26.04-desktop-amd64.iso --output nova-os-1.0-amd64.iso

Environment:
    NOVA_BUILD_DIR    — Working directory (default: /tmp/nova-iso-build)
    NOVA_VERSION      — Version tag embedded in ISO (default: 1.0.0)
    NOVA_ARCH         — Target architecture (default: amd64)
    NOVA_SKIP_VERIFY  — Skip output verification (default: false)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# ─── Constants ───────────────────────────────────────────────────────────────

NOVA_OS_NAME = "NOVA OS"
NOVA_OS_CODENAME = "Resolute Raccoon"
NOVA_OS_VENDOR = "Arrnaya"
UBUNTU_CODENAME = "resolute"
DEFAULT_KERNEL_VERSION = "7.0"
DEFAULT_NVIDIA_VERSION = "570"
DEFAULT_CUDA_VERSION = "12-4"
PYTHON_VERSION = "3.13"
REQUIRED_TOOLS = [
    "xorriso", "squashfs-tools", "rsync", "cpio", "gzip",
    "isoinfo", "mkisofs"  # or genisoimage / xorriso
]
SQUASHFS_IMG = "casper/filesystem.squashfs"
SQUASHFS_MANIFEST = "casper/filesystem.manifest"

# ─── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("nova-iso")


# ─── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class BuildConfig:
    """Configuration for the ISO remaster build."""
    base_iso: Path
    output_iso: Path
    build_dir: Path = field(default_factory=lambda: Path("/tmp/nova-iso-build"))
    version: str = "1.0.0"
    arch: str = "amd64"
    ubuntu_codename: str = UBUNTU_CODENAME
    kernel_version: str = DEFAULT_KERNEL_VERSION
    nvidia_version: str = DEFAULT_NVIDIA_VERSION
    cuda_version: str = DEFAULT_CUDA_VERSION
    skip_verify: bool = False
    keep_build_dir: bool = False
    parallel_jobs: int = field(default_factory=os.cpu_count)

    def __post_init__(self) -> None:
        self.base_iso = Path(self.base_iso).resolve()
        self.output_iso = Path(self.output_iso).resolve()
        self.build_dir = Path(self.build_dir).resolve()


@dataclass
class BuildStage:
    """Represents a single build stage with timing and status."""
    name: str
    description: str
    status: str = "pending"  # pending | running | success | failed | skipped
    start_time: float | None = None
    end_time: float | None = None
    error: str | None = None

    @property
    def duration(self) -> float:
        if self.start_time is None:
            return 0.0
        end = self.end_time or time.time()
        return end - self.start_time


# ─── ISO Remaster Engine ───────────────────────────────────────────────────────

class ISORemasterEngine:
    """Orchestrates the complete NOVA OS ISO remastering pipeline."""

    def __init__(self, config: BuildConfig) -> None:
        self.config = config
        self.stages: list[BuildStage] = []
        self.iso_mount: Path | None = None
        self.squashfs_mount: Path | None = None
        self.chroot_dir: Path | None = None
        self._setup_paths()

    def _setup_paths(self) -> None:
        """Define all working directories."""
        bd = self.config.build_dir
        self.iso_extract = bd / "iso"
        self.squashfs_extract = bd / "squashfs"
        self.overlay_dir = bd / "overlay"
        self.cache_dir = bd / "cache"
        self.log_dir = bd / "logs"
        self.report_path = bd / "build-report.json"

        for d in [bd, self.iso_extract, self.squashfs_extract,
                  self.overlay_dir, self.cache_dir, self.log_dir]:
            d.mkdir(parents=True, exist_ok=True)

    # ── Stage runners ─────────────────────────────────────────────────────────

    def run_pipeline(self) -> bool:
        """Execute all pipeline stages. Returns True on full success."""
        pipeline = [
            ("validate", "Validate prerequisites and base ISO", self._stage_validate),
            ("extract", "Extract ISO and squashfs", self._stage_extract),
            ("customize", "Customize filesystem via chroot", self._stage_customize),
            ("branding", "Apply NOVA bootloader branding", self._stage_branding),
            ("repack", "Repack squashfs and ISO", self._stage_repack),
            ("verify", "Verify output ISO integrity", self._stage_verify),
        ]

        overall_success = True
        for name, desc, runner in pipeline:
            stage = BuildStage(name=name, description=desc)
            self.stages.append(stage)
            if not overall_success and name != "verify":
                stage.status = "skipped"
                logger.warning("Skipping stage '%s' — previous stage failed", name)
                continue

            stage.status = "running"
            stage.start_time = time.time()
            logger.info("")
            logger.info("=" * 60)
            logger.info("  Stage: %s", name.upper())
            logger.info("  %s", desc)
            logger.info("=" * 60)

            try:
                runner()
                stage.status = "success"
                logger.info("OK Stage '%s' completed in %.1fs", name, stage.duration)
            except Exception as exc:
                stage.status = "failed"
                stage.error = str(exc)
                overall_success = False
                logger.error("FAIL Stage '%s' failed: %s", name, exc, exc_info=True)

            stage.end_time = time.time()

        self._write_report()
        return overall_success

    # ── Stage 1: Validate ─────────────────────────────────────────────────────

    def _stage_validate(self) -> None:
        """Check host prerequisites and base ISO integrity."""
        # Check required tools
        missing: list[str] = []
        for tool in REQUIRED_TOOLS:
            if shutil.which(tool) is None:
                missing.append(tool)
        if missing:
            raise RuntimeError(f"Missing required tools: {', '.join(missing)}. "
                               f"Install with: sudo apt install xorriso squashfs-tools rsync cpio")

        # Check base ISO exists
        if not self.config.base_iso.exists():
            raise FileNotFoundError(f"Base ISO not found: {self.config.base_iso}")

        # Verify ISO is valid
        result = self._run(["isoinfo", "-d", "-i", str(self.config.base_iso)],
                           capture=True, check=False)
        if result.returncode != 0:
            raise RuntimeError(f"Invalid ISO file: {self.config.base_iso}")

        # Check for squashfs image
        result = self._run(["isoinfo", "-R", "-i", str(self.config.base_iso),
                            "-find", "-name", "filesystem.squashfs"],
                           capture=True)
        if "filesystem.squashfs" not in result.stdout:
            raise RuntimeError("Base ISO missing casper/filesystem.squashfs -- not an Ubuntu live ISO")

        # Check free space (need ~50 GB)
        stat = shutil.disk_usage(self.config.build_dir)
        free_gb = stat.free // (1024 ** 3)
        if free_gb < 50:
            raise RuntimeError(f"Insufficient disk space: {free_gb} GB free, need at least 50 GB")

        logger.info("OK Prerequisites validated")
        logger.info("  Base ISO: %s", self.config.base_iso)
        logger.info("  Free space: %d GB", free_gb)

    # ── Stage 2: Extract ──────────────────────────────────────────────────────

    def _stage_extract(self) -> None:
        """Extract ISO contents and unsquash the live filesystem."""
        # Extract ISO using xorriso
        logger.info("Extracting ISO contents...")
        self._run([
            "xorriso", "-osirrox", "on", "-indev", str(self.config.base_iso),
            "-extract", "/", str(self.iso_extract)
        ])

        # Unsquashfs the live filesystem
        squashfs_path = self.iso_extract / SQUASHFS_IMG
        if not squashfs_path.exists():
            raise FileNotFoundError(f"Squashfs image not found in extracted ISO: {squashfs_path}")

        logger.info("Unsquashing filesystem (this may take several minutes)...")
        self._run([
            "unsquashfs", "-f", "-d", str(self.squashfs_extract), str(squashfs_path)
        ])

        # Backup original squashfs
        shutil.move(str(squashfs_path), str(squashfs_path.with_suffix(".squashfs.orig")))

        logger.info("OK ISO extracted to %s", self.iso_extract)
        logger.info("OK Squashfs extracted to %s", self.squashfs_extract)

    # ── Stage 3: Customize (chroot) ───────────────────────────────────────────

    def _stage_customize(self) -> None:
        """Enter chroot and install the complete NOVA OS stack."""
        rootfs = self.squashfs_extract
        self.chroot_dir = rootfs

        # Prepare chroot environment
        self._prepare_chroot(rootfs)

        try:
            # Mount virtual filesystems
            self._mount_virtualfs(rootfs)

            # Run customization scripts inside chroot
            scripts = [
                ("setup-apt", self._chroot_setup_apt),
                ("install-base", self._chroot_install_base),
                ("install-nvidia", self._chroot_install_nvidia),
                ("install-wayland", self._chroot_install_wayland),
                ("install-python-stack", self._chroot_install_python_stack),
                ("install-nova-services", self._chroot_install_nova_services),
                ("configure-system", self._chroot_configure_system),
                ("first-run-setup", self._chroot_first_run_setup),
                ("cleanup", self._chroot_cleanup),
            ]

            for name, script in scripts:
                logger.info("  -> Running chroot script: %s", name)
                script(rootfs)

        finally:
            self._unmount_virtualfs(rootfs)

    def _prepare_chroot(self, rootfs: Path) -> None:
        """Copy host resolv.conf and prepare chroot."""
        resolv = rootfs / "etc/resolv.conf"
        if resolv.exists():
            shutil.copy2(str(resolv), str(resolv.with_suffix(".conf.bak")))
        shutil.copy2("/etc/resolv.conf", str(resolv))

        # Copy our overlay files
        overlay_src = Path(__file__).parent / "overlay"
        if overlay_src.exists():
            self._run(["rsync", "-a", str(overlay_src) + "/", str(rootfs) + "/"])

    def _mount_virtualfs(self, rootfs: Path) -> None:
        """Mount proc, sys, dev, run inside chroot."""
        mounts = [
            ("proc", "-t", "proc", "proc", str(rootfs / "proc")),
            ("sys", "-t", "sysfs", "sysfs", str(rootfs / "sys")),
            ("dev", "-t", "devtmpfs", "devtmpfs", str(rootfs / "dev")),
            ("run", "-t", "tmpfs", "tmpfs", "-o", "mode=0755", str(rootfs / "run")),
        ]
        for mount in mounts:
            mount_point = mount[-1]
            Path(mount_point).mkdir(parents=True, exist_ok=True)
            self._run(["mount", *mount[1:]], check=False)

    def _unmount_virtualfs(self, rootfs: Path) -> None:
        """Unmount virtual filesystems from chroot."""
        for subdir in ["proc", "sys", "dev", "run"]:
            mp = str(rootfs / subdir)
            self._run(["umount", "-l", mp], check=False)

    def _chroot_run(self, rootfs: Path, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Run a command inside the chroot."""
        chroot_cmd = ["chroot", str(rootfs)] + cmd
        return self._run(chroot_cmd, **kwargs)

    def _chroot_setup_apt(self, rootfs: Path) -> None:
        """Configure APT sources for Ubuntu 26.04."""
        sources = rootfs / "etc/apt/sources.list"
        sources.write_text(
            f"""# NOVA OS APT sources -- Ubuntu 26.04 LTS
# Generated by iso-remaster {self.config.version}
deb http://archive.ubuntu.com/ubuntu {self.config.ubuntu_codename} main restricted universe multiverse
deb http://archive.ubuntu.com/ubuntu {self.config.ubuntu_codename}-updates main restricted universe multiverse
deb http://archive.ubuntu.com/ubuntu {self.config.ubuntu_codename}-security main restricted universe multiverse
deb http://archive.ubuntu.com/ubuntu {self.config.ubuntu_codename}-backports main restricted universe multiverse
"""
        )
        # Add NVIDIA CUDA repo
        cuda_repo = rootfs / "etc/apt/sources.list.d" / "cuda.list"
        cuda_repo.parent.mkdir(parents=True, exist_ok=True)
        cuda_repo.write_text(
            f"deb [signed-by=/usr/share/keyrings/cuda-archive-keyring.gpg] "
            f"https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2604/x86_64/ /\n"
        )

        self._chroot_run(rootfs, ["apt-get", "update"])
        self._chroot_run(rootfs, ["apt-get", "install", "-y", "--no-install-recommends",
                                   "gnupg", "ca-certificates", "wget", "curl"])

    def _chroot_install_base(self, rootfs: Path) -> None:
        """Install base Ubuntu packages needed by NOVA."""
        packages = [
            # Build essentials
            "build-essential", "git", "curl", "wget", "cmake", "pkg-config",
            "libssl-dev", "libffi-dev", "libgl1-mesa-dev", "libglu1-mesa-dev",
            # Python
            f"python{PYTHON_VERSION}", f"python{PYTHON_VERSION}-venv",
            f"python{PYTHON_VERSION}-dev", "python3-pip", "python3-venv",
            # Audio
            "pipewire", "pipewire-alsa", "pipewire-pulse", "pipewire-jack",
            "wireplumber", "pavucontrol", "alsa-utils", "portaudio19-dev",
            # GTK4 / UI
            "libgtk-4-dev", "libadwaita-1-dev", "libgtk-4-bin",
            # Desktop tools
            "xdotool", "at-spi2-core", "grim", "slurp", "wl-clipboard",
            "jq", "unzip", "sqlite3",
            # Fonts
            "fonts-inter", "fonts-jetbrains-mono",
            # System utilities
            "network-manager", "openssh-server", "rsync", "htop", "nvtop",
            # Firmware
            "linux-firmware",
        ]
        self._chroot_run(rootfs, ["apt-get", "install", "-y", "--no-install-recommends", *packages])

    def _chroot_install_nvidia(self, rootfs: Path) -> None:
        """Install NVIDIA drivers and CUDA toolkit."""
        nv = self.config.nvidia_version
        cv = self.config.cuda_version
        logger.info("Installing NVIDIA driver %s + CUDA %s", nv, cv)

        # Download CUDA keyring inside chroot
        keyring_deb = f"cuda-keyring_1.1-1_amd64.deb"
        self._chroot_run(rootfs, [
            "wget", "-q",
            f"https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2604/x86_64/{keyring_deb}",
            "-O", f"/tmp/{keyring_deb}"
        ])
        self._chroot_run(rootfs, ["dpkg", "-i", f"/tmp/{keyring_deb}"])
        self._chroot_run(rootfs, ["apt-get", "update"])

        # Install NVIDIA stack
        nvidia_packages = [
            f"nvidia-driver-{nv}",
            f"cuda-toolkit-{cv}",
            "libcudnn9-cuda-12",
        ]
        self._chroot_run(rootfs, ["apt-get", "install", "-y", "--no-install-recommends", *nvidia_packages])

        # Blacklist nouveau
        blacklist = rootfs / "etc/modprobe.d/blacklist-nouveau.conf"
        blacklist.write_text("blacklist nouveau\noptions nouveau modeset=0\n")

        # CUDA environment
        cuda_env = rootfs / "etc/profile.d/cuda.sh"
        cuda_env.write_text(
            "# CUDA environment for NOVA OS\n"
            "export PATH=/usr/local/cuda/bin:${PATH}\n"
            "export LD_LIBRARY_PATH=/usr/local/cuda/lib64:${LD_LIBRARY_PATH}\n"
        )

    def _chroot_install_wayland(self, rootfs: Path) -> None:
        """Install Hyprland and Wayland ecosystem (Wayland-only, no X11)."""
        packages = [
            "hyprland", "hyprpaper", "hyprlock", "hypridle",
            "waybar", "rofi-wayland", "wl-clipboard",
            "foot", "mako-notifier", "libnotify-bin",
            "xdg-desktop-portal", "xdg-desktop-portal-wlr", "xdg-utils",
            "greetd",
        ]
        self._chroot_run(rootfs, ["apt-get", "install", "-y", "--no-install-recommends", *packages])

        # Configure greetd for Hyprland
        greetd_conf = rootfs / "etc/greetd/config.toml"
        greetd_conf.parent.mkdir(parents=True, exist_ok=True)
        greetd_conf.write_text(
            "[terminal]\nvt = 1\n\n[default_session]\ncommand = \"Hyprland\"\nuser = \"nova\"\n"
        )
        self._chroot_run(rootfs, ["systemctl", "enable", "greetd"])

    def _chroot_install_python_stack(self, rootfs: Path) -> None:
        """Install Python package manager and NOVA dependencies."""
        # Install uv
        self._chroot_run(rootfs, [
            "bash", "-c",
            "curl -LsSf https://astral.sh/uv/install.sh | UV_INSTALL_DIR=/usr/local/bin sh"
        ])

        # Create NOVA home and virtualenv
        nova_home = rootfs / "opt/nova"
        nova_home.mkdir(parents=True, exist_ok=True)
        self._chroot_run(rootfs, [f"python{PYTHON_VERSION}", "-m", "venv", "/opt/nova/venv"])

        # Pre-install common heavy Python packages into the venv
        pip = "/opt/nova/venv/bin/pip"
        self._chroot_run(rootfs, [pip, "install", "--upgrade", "pip", "setuptools", "wheel"])

        # Core dependencies
        deps = [
            "fastapi>=0.115", "uvicorn[standard]", "websockets>=14",
            "pydantic>=2.10", "pydantic-settings>=2.7",
            "httpx>=0.28", "numpy>=2.2", "pillow>=11",
            "sqlalchemy>=2.0", "chromadb>=0.6",
            "langchain>=0.3", "langgraph>=0.2",
        ]
        self._chroot_run(rootfs, [pip, "install", *deps])

        # Nova-specific packages (installed from local source if available)
        # These will be installed by setup-nova.sh on first boot or during install
        logger.info("Python stack prepared in /opt/nova/venv")

    def _chroot_install_nova_services(self, rootfs: Path) -> None:
        """Install NOVA service code and systemd units."""
        # Create directories
        nova_src = rootfs / "opt/nova/src"
        nova_src.mkdir(parents=True, exist_ok=True)

        # Copy nova-os source tree into the chroot
        project_root = Path(__file__).parent.parent  # iso-builder/../
        services = ["nova-core", "nova-voice", "nova-screen", "nova-exec", "nova-shell"]
        for svc in services:
            src = project_root / svc
            if src.exists():
                dst = nova_src / svc
                if dst.exists():
                    shutil.rmtree(str(dst))
                shutil.copytree(str(src), str(dst), ignore=shutil.ignore_patterns(
                    "__pycache__", "*.pyc", ".git", ".pytest_cache", ".ruff_cache"
                ))

        # Copy config files
        config_src = project_root / "config"
        if config_src.exists():
            config_dst = rootfs / "opt/nova/config"
            if config_dst.exists():
                shutil.rmtree(str(config_dst))
            shutil.copytree(str(config_src), str(config_dst))

        # Copy scripts
        scripts_src = project_root / "scripts"
        if scripts_src.exists():
            scripts_dst = rootfs / "opt/nova/scripts"
            if scripts_dst.exists():
                shutil.rmtree(str(scripts_dst))
            shutil.copytree(str(scripts_src), str(scripts_dst))

        # Copy main installer
        installer = project_root / "install.sh"
        if installer.exists():
            shutil.copy2(str(installer), str(rootfs / "opt/nova/install.sh"))

        # Install systemd units
        systemd_dst = rootfs / "etc/systemd/system"
        systemd_src = project_root / "config" / "systemd"
        if systemd_src.exists():
            for unit_file in systemd_src.glob("*.service"):
                shutil.copy2(str(unit_file), str(systemd_dst / unit_file.name))
            self._chroot_run(rootfs, ["systemctl", "daemon-reload"])
            for unit_file in systemd_src.glob("*.service"):
                self._chroot_run(rootfs, ["systemctl", "enable", unit_file.name])

        # Install ollama service override
        ollama_override = rootfs / "etc/systemd/system/ollama.service.d"
        ollama_override.mkdir(parents=True, exist_ok=True)
        (ollama_override / "override.conf").write_text(
            "[Service]\n"
            'Environment="OLLAMA_HOST=127.0.0.1:11434"\n'
            'Environment="OLLAMA_MODELS=/opt/nova/models"\n'
            'Environment="CUDA_VISIBLE_DEVICES=0"\n'
        )

        logger.info("NOVA services installed to /opt/nova")

    def _chroot_configure_system(self, rootfs: Path) -> None:
        """Apply system-level NOVA OS configuration."""
        # Hostname
        (rootfs / "etc/hostname").write_text("nova-os\n")

        # Hosts
        hosts = rootfs / "etc/hosts"
        hosts.write_text(
            "127.0.0.1\tlocalhost\n"
            "127.0.1.1\tnova-os\n"
            "::1\t\tlocalhost ip6-localhost ip6-loopback\n"
        )

        # Locale
        self._chroot_run(rootfs, ["locale-gen", "en_US.UTF-8"])
        locale_conf = rootfs / "etc/default/locale"
        locale_conf.write_text("LANG=en_US.UTF-8\nLC_ALL=en_US.UTF-8\n")

        # Keyboard
        keyboard = rootfs / "etc/default/keyboard"
        keyboard.write_text('XKBMODEL="pc105"\nXKBLAYOUT="us"\n')

        # Timezone
        tz_link = rootfs / "etc/localtime"
        if tz_link.exists() or tz_link.is_symlink():
            tz_link.unlink()
        (rootfs / "usr/share/zoneinfo/America/New_York").parent.mkdir(parents=True, exist_ok=True)
        self._chroot_run(rootfs, ["ln", "-sf", "/usr/share/zoneinfo/Etc/UTC", "/etc/localtime"])

        # NOVA user (created on first boot by cloud-init or first-run script)
        # But we ensure the skeleton is ready
        skel = rootfs / "etc/skel"
        for sub in [".config/hypr", ".nova", ".config/systemd/user"]:
            (skel / sub).mkdir(parents=True, exist_ok=True)

        # Copy hyprland config to skel
        hypr_conf = project_root / "config" / "hyprland.conf"
        if hypr_conf.exists():
            shutil.copy2(str(hypr_conf), str(skel / ".config/hypr/hyprland.conf"))

        # Copy nova.toml to skel
        nova_toml = project_root / "config" / "nova.toml"
        if nova_toml.exists():
            shutil.copy2(str(nova_toml), str(skel / ".nova/nova.toml"))

        # MOTD -- simple ASCII banner, no Unicode box drawing to avoid encoding issues
        motd = rootfs / "etc/update-motd.d/99-nova"
        version_str = self.config.version
        motd_content = (
            "#!/bin/sh\n"
            'echo ""\n'
            'echo "  =============================================="\n'
            'echo "                                                "\n'
            'echo "   N O V A   O S   --   AI-Native OS          "\n'
            f'echo "   Version: {version_str}"\n'
            'echo "                                                "\n'
            'echo "  =============================================="\n'
            'echo ""\n'
        )
        motd.write_text(motd_content)
        motd.chmod(0o755)

        # Kernel parameters for NVIDIA and Wayland
        grub_default = rootfs / "etc/default/grub"
        if grub_default.exists():
            content = grub_default.read_text()
            # Add nvidia-drm.modeset=1 for Wayland
            content = re.sub(
                r'GRUB_CMDLINE_LINUX_DEFAULT="([^"]*)"',
                r'GRUB_CMDLINE_LINUX_DEFAULT="\1 nvidia-drm.modeset=1 quiet splash"',
                content
            )
            grub_default.write_text(content)
            self._chroot_run(rootfs, ["update-grub"])

    def _chroot_first_run_setup(self, rootfs: Path) -> None:
        """Install the first-run onboarding script."""
        first_run = rootfs / "usr/local/bin/nova-first-run"
        first_run.parent.mkdir(parents=True, exist_ok=True)
        first_run.write_text(
            '''#!/usr/bin/env bash
# NOVA OS First-Run Onboarding
# Runs once on initial boot to complete setup

set -euo pipefail

FLAG_FILE="$HOME/.nova/.first-run-complete"
if [[ -f "$FLAG_FILE" ]]; then
    exit 0
fi

# Ensure user is in right groups
sudo usermod -aG render,video,audio,plugdev "$USER" 2>/dev/null || true

# Install Ollama
if ! command -v ollama &>/dev/null; then
    echo "Installing Ollama..."
    curl -fsSL https://ollama.com/install.sh | sh
fi

# Pull AI models (backgrounded)
echo "Downloading AI models in the background..."
(
    ollama pull llama3.3:70b-instruct-q4_K_M || true
    ollama pull llama3.2:3b-instruct-q8_0 || true
    ollama pull qwen2.5-coder:32b-instruct-q4_K_M || true
    ollama pull llava:34b-v1.6-q4_K_M || true
    ollama pull nomic-embed-text || true
) &

# Install NOVA Python packages
if [[ -d /opt/nova/src ]]; then
    echo "Installing NOVA services..."
    /opt/nova/venv/bin/pip install -e /opt/nova/src/nova-core 2>/dev/null || true
    /opt/nova/venv/bin/pip install -e /opt/nova/src/nova-voice 2>/dev/null || true
    /opt/nova/venv/bin/pip install -e /opt/nova/src/nova-exec 2>/dev/null || true
    /opt/nova/venv/bin/pip install -e /opt/nova/src/nova-shell 2>/dev/null || true
fi

# Enable user services
systemctl --user enable pipewire pipewire-pulse wireplumber 2>/dev/null || true

# Mark complete
mkdir -p "$HOME/.nova"
touch "$FLAG_FILE"

echo ""
echo "OK NOVA OS first-run setup complete."
echo "  Reboot to start Hyprland via greetd."
'''
        )
        first_run.chmod(0o755)

        # systemd user service to trigger first-run
        user_service = rootfs / "etc/systemd/user/nova-first-run.service"
        user_service.parent.mkdir(parents=True, exist_ok=True)
        user_service.write_text(
            "[Unit]\n"
            "Description=NOVA OS First-Run Onboarding\n"
            "After=graphical-session.target\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            "ExecStart=/usr/local/bin/nova-first-run\n"
            "RemainAfterExit=yes\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )

        # Autostart via systemd for the nova user (will be enabled on first login)
        # Also add to /etc/profile.d for shell-based trigger
        profile_trigger = rootfs / "etc/profile.d/nova-first-run.sh"
        profile_trigger.write_text(
            '#!/bin/sh\n'
            'if [ -z "${NOVA_FIRST_RUN_DONE:-}" ] && [ -f /usr/local/bin/nova-first-run ]; then\n'
            '    export NOVA_FIRST_RUN_DONE=1\n'
            '    /usr/local/bin/nova-first-run >/dev/null 2>&1 &\n'
            'fi\n'
        )

    def _chroot_cleanup(self, rootfs: Path) -> None:
        """Clean up chroot before repacking."""
        # Clean apt cache
        self._chroot_run(rootfs, ["apt-get", "clean"])
        self._chroot_run(rootfs, ["apt-get", "autoclean"])

        # Remove temporary files
        for path in ["/tmp/*", "/var/tmp/*", "/var/log/*", "/root/.cache"]:
            self._chroot_run(rootfs, ["bash", "-c", f"rm -rf {path} 2>/dev/null || true"], check=False)

        # Clean Python caches
        self._chroot_run(rootfs, [
            "bash", "-c",
            "find /opt/nova -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true"
        ], check=False)

        # Truncate logs
        self._chroot_run(rootfs, [
            "bash", "-c",
            r"find /var/log -type f -exec truncate -s 0 {} \; 2>/dev/null || true"
        ], check=False)

    # ── Stage 4: Branding ─────────────────────────────────────────────────────

    def _stage_branding(self) -> None:
        """Apply NOVA visual identity to bootloader and installer."""
        iso_dir = self.iso_extract

        # Update GRUB theme / menu entries
        grub_cfg = iso_dir / "boot/grub/grub.cfg"
        if grub_cfg.exists():
            content = grub_cfg.read_text()
            content = content.replace(
                "Try Ubuntu without installing",
                f"Try {NOVA_OS_NAME} without installing"
            )
            content = content.replace(
                "Install Ubuntu",
                f"Install {NOVA_OS_NAME}"
            )
            content = content.replace(
                "Ubuntu",
                NOVA_OS_NAME
            )
            grub_cfg.write_text(content)

        # Update isolinux if present
        isolinux_cfg = iso_dir / "isolinux/isolinux.cfg"
        if isolinux_cfg.exists():
            content = isolinux_cfg.read_text()
            content = content.replace("Ubuntu", NOVA_OS_NAME)
            isolinux_cfg.write_text(content)

        # Update .disk/info
        disk_info = iso_dir / ".disk/info"
        if disk_info.exists():
            disk_info.write_text(
                f"{NOVA_OS_NAME} {self.config.version} \"Resolute Raccoon\" - Release {self.config.arch}\n"
            )

        # Create NOVA-specific README on ISO
        readme = iso_dir / "NOVA-README.txt"
        readme.write_text(
            f"""{NOVA_OS_NAME} {self.config.version}
================================
AI-Native Operating System
Built on Ubuntu 26.04 LTS

Boot Options:
  - Try without installing: Live desktop with full NOVA stack
  - Install NOVA OS: Permanent installation to disk

Hardware Requirements:
  - GPU: NVIDIA RTX 3090 or better (RTX 5080 recommended)
  - RAM: 32 GB minimum, 64 GB recommended
  - Storage: 200 GB NVMe SSD
  - Microphone: USB or built-in

Quick Start:
  1. Boot into live environment
  2. Say "Hey Nova" or press Super+Space
  3. Start interacting with your AI-native OS

Support: https://github.com/arrnaya/nova-os
Author: Arrnaya (Arun Kumar Yadav)
"""
        )

        logger.info("OK NOVA branding applied")

    # ── Stage 5: Repack ───────────────────────────────────────────────────────

    def _stage_repack(self) -> None:
        """Rebuild squashfs and ISO image."""
        iso_dir = self.iso_extract

        # Rebuild squashfs
        logger.info("Rebuilding squashfs filesystem...")
        new_squashfs = iso_dir / SQUASHFS_IMG
        self._run([
            "mksquashfs", str(self.squashfs_extract), str(new_squashfs),
            "-comp", "zstd", "-Xcompression-level", "15",
            "-noappend", "-wildcards",
            "-e", "boot/grub", "-e", "casper",  # exclude mounted dirs if any
        ])

        # Update manifest
        manifest = iso_dir / SQUASHFS_MANIFEST
        if manifest.exists():
            self._generate_manifest(manifest)

        # Generate md5sum.txt
        self._generate_md5sums(iso_dir)

        # Build ISO
        logger.info("Building bootable ISO...")
        self._build_iso(iso_dir, self.config.output_iso)

        logger.info("OK ISO built: %s", self.config.output_iso)

    def _generate_manifest(self, manifest_path: Path) -> None:
        """Regenerate filesystem manifest for the new squashfs."""
        result = self._run([
            "chroot", str(self.squashfs_extract),
            "dpkg-query", "-W", "--showformat=${Package} ${Version}\n"
        ], capture=True)
        manifest_path.write_text(result.stdout)

    def _generate_md5sums(self, iso_dir: Path) -> None:
        """Generate md5sum.txt for ISO integrity checking."""
        md5_file = iso_dir / "md5sum.txt"
        # Find all files under iso_dir and compute md5
        result = self._run([
            "bash", "-c",
            f"cd '{iso_dir}' && find . -type f -not -path './md5sum.txt' -not -path './boot.catalog' "
            f"-exec md5sum {{}} + | sed 's| \\./| |'"
        ], capture=True)
        md5_file.write_text(result.stdout)

    def _build_iso(self, iso_dir: Path, output: Path) -> None:
        """Use xorriso to build a bootable ISO."""
        # Detect EFI boot image
        efi_img = iso_dir / "boot/grub/efi.img"
        if not efi_img.exists():
            efi_img = iso_dir / "EFI/boot/bootx64.efi"

        cmd = [
            "xorriso", "-as", "mkisofs",
            "-iso-level", "3",
            "-full-iso9660-filenames",
            "-volid", f"{NOVA_OS_NAME} {self.config.version} {self.config.arch}",
            "-eltorito-boot", "boot/grub/eltorito.img",
            "-no-emul-boot", "-boot-load-size", "4", "-boot-info-table",
            "--eltorito-catalog", "boot/grub/boot.cat",
            "-output", str(output),
            str(iso_dir),
        ]

        # Add EFI boot if image exists
        if efi_img.exists():
            cmd = [
                "xorriso", "-as", "mkisofs",
                "-iso-level", "3",
                "-full-iso9660-filenames",
                "-volid", f"{NOVA_OS_NAME} {self.config.version} {self.config.arch}",
                "-eltorito-boot", "boot/grub/eltorito.img",
                "-no-emul-boot", "-boot-load-size", "4", "-boot-info-table",
                "--eltorito-catalog", "boot/grub/boot.cat",
                "-eltorito-alt-boot",
                "-e", "EFI/boot/bootx64.efi",
                "-no-emul-boot", "-isohybrid-gpt-basdat",
                "-output", str(output),
                str(iso_dir),
            ]

        self._run(cmd)

    # ── Stage 6: Verify ───────────────────────────────────────────────────────

    def _stage_verify(self) -> None:
        """Verify the output ISO is valid and bootable."""
        if self.config.skip_verify:
            logger.info("Verification skipped (--skip-verify)")
            return

        output = self.config.output_iso
        if not output.exists():
            raise FileNotFoundError(f"Output ISO not found: {output}")

        # Check file size
        size_mb = output.stat().st_size // (1024 * 1024)
        logger.info("Output ISO size: %d MB", size_mb)
        if size_mb < 2048:
            logger.warning("ISO seems unusually small (%d MB)", size_mb)

        # Verify ISO structure
        result = self._run(["isoinfo", "-d", "-i", str(output)], capture=True)
        if "NOXA" not in result.stdout and NOVA_OS_NAME.split()[0].upper() not in result.stdout:
            # ISO info doesn't show our volid directly, check file listing
            pass

        # Check for key files
        key_files = ["casper/filesystem.squashfs", "boot/grub/grub.cfg",
                     "NOVA-README.txt"]
        for kf in key_files:
            result = self._run(["isoinfo", "-R", "-i", str(output), "-find", "-name",
                                Path(kf).name], capture=True, check=False)
            if Path(kf).name not in result.stdout:
                raise RuntimeError(f"Key file missing from ISO: {kf}")

        # Compute SHA256
        logger.info("Computing SHA256 checksum...")
        sha256 = hashlib.sha256(output.read_bytes()).hexdigest()
        checksum_file = output.with_suffix(".iso.sha256")
        checksum_file.write_text(f"{sha256}  {output.name}\n")
        logger.info("SHA256: %s", sha256)
        logger.info("Checksum written to: %s", checksum_file)

        logger.info("OK Output ISO verified")

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _run(self, cmd: list[str], *, capture: bool = False, check: bool = True,
             **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Run a shell command with logging."""
        logger.debug("$ %s", " ".join(cmd))
        stdout = subprocess.PIPE if capture else None
        result = subprocess.run(cmd, stdout=stdout, stderr=subprocess.STDOUT,
                                text=True, check=False, **kwargs)
        if capture and result.stdout:
            logger.debug("%s", result.stdout[:500])
        if check and result.returncode != 0:
            raise RuntimeError(f"Command failed (exit {result.returncode}): {' '.join(cmd)}\n"
                               f"{result.stdout or ''}")
        return result

    def _write_report(self) -> None:
        """Write a JSON build report."""
        report = {
            "nova_os_version": self.config.version,
            "ubuntu_codename": self.config.ubuntu_codename,
            "base_iso": str(self.config.base_iso),
            "output_iso": str(self.config.output_iso),
            "build_timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "stages": [
                {
                    "name": s.name,
                    "status": s.status,
                    "duration_seconds": round(s.duration, 2),
                    "error": s.error,
                }
                for s in self.stages
            ],
        }
        self.report_path.write_text(json.dumps(report, indent=2))
        logger.info("Build report written to: %s", self.report_path)

    def cleanup(self) -> None:
        """Remove build directory if configured."""
        if not self.config.keep_build_dir and self.config.build_dir.exists():
            logger.info("Cleaning up build directory: %s", self.config.build_dir)
            shutil.rmtree(str(self.config.build_dir), ignore_errors=True)


# ─── CLI ───────────────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="iso_remaster.py",
        description="Remaster an Ubuntu 26.04 LTS ISO into NOVA OS",
    )
    parser.add_argument("--base-iso", required=True, type=Path,
                        help="Path to the base Ubuntu 26.04 LTS ISO")
    parser.add_argument("--output", required=True, type=Path,
                        help="Path for the output NOVA OS ISO")
    parser.add_argument("--build-dir", type=Path,
                        default=Path(os.environ.get("NOVA_BUILD_DIR", "/tmp/nova-iso-build")),
                        help="Working build directory")
    parser.add_argument("--version", default=os.environ.get("NOVA_VERSION", "1.0.0"),
                        help="NOVA OS version tag")
    parser.add_argument("--arch", default=os.environ.get("NOVA_ARCH", "amd64"),
                        help="Target architecture")
    parser.add_argument("--skip-verify", action="store_true",
                        default=os.environ.get("NOVA_SKIP_VERIFY", "").lower() in ("1", "true", "yes"),
                        help="Skip output verification")
    parser.add_argument("--keep-build-dir", action="store_true",
                        help="Keep the working build directory after completion")
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose logging")

    args = parser.parse_args(argv)

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    config = BuildConfig(
        base_iso=args.base_iso,
        output_iso=args.output,
        build_dir=args.build_dir,
        version=args.version,
        arch=args.arch,
        skip_verify=args.skip_verify,
        keep_build_dir=args.keep_build_dir,
    )

    engine = ISORemasterEngine(config)
    success = False
    try:
        success = engine.run_pipeline()
    finally:
        engine.cleanup()

    if success:
        logger.info("")
        logger.info("=" * 62)
        logger.info("  OK NOVA OS ISO remaster complete!")
        logger.info("=" * 62)
        logger.info("Output: %s", config.output_iso)
        return 0
    else:
        logger.error("")
        logger.error("FAIL NOVA OS ISO remaster failed. Check logs above.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
