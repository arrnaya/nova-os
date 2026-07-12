#!/usr/bin/env python3
"""
build-iso.py — NOVA OS ISO Builder
====================================
Downloads the Ubuntu 26.04 LTS Server ISO, injects NOVA OS autoinstall
configuration, packages the NOVA source tree as a payload, and produces a
bootable NOVA OS installer ISO.

Usage:
    python3 build-iso.py [options]

Examples:
    python3 build-iso.py                          # Build with defaults
    python3 build-iso.py --output nova-os.iso     # Custom output name
    python3 build-iso.py --skip-download          # Use cached ISO
    python3 build-iso.py --network-config static.yaml

Requires (Ubuntu/Debian):
    sudo apt install -y xorriso isolinux grub-pc-bin mtools
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Optional

# ─── Constants ─────────────────────────────────────────────────────────────────

UBUNTU_VERSION = "26.04"
UBUNTU_CODENAME = "resolute"
ISO_URL = (
    "https://releases.ubuntu.com/26.04/"
    "ubuntu-26.04-live-server-amd64.iso"
)
ISO_SHA256_URL = ISO_URL + ".sha256"
ISO_FILENAME = "ubuntu-26.04-live-server-amd64.iso"

NOVA_PAYLOAD_DIRS = [
    "config",
    "scripts",
    "nova-core",
    "nova-voice",
    "nova-exec",
    "nova-screen",
    "nova-shell",
    "nova-integration",
    "nova-performance",
    "nova-utility",
    "crypto-guard",
    "docs",
    "Makefile",
    "README.md",
    "AGENT_SPEC.md",
]

NOVA_PAYLOAD_FILES = [
    "install.sh",
]

# GRUB menu entry template for autoinstall
# console=ttyS0,115200n8 is appended so headless/QEMU serial capture works.
GRUB_MENU_ENTRY = """
serial --unit=0 --speed=115200 --word=8 --parity=no --stop=1
terminal_output serial
set timeout_style=hidden
set timeout=5
set default=0

menuentry "Install NOVA OS (autoinstall)" {
    set gfxpayload=keep
    linux   /casper/vmlinuz quiet autoinstall ds=nocloud\;s=/cdrom/nocloud/ console=ttyS0,115200n8 ---
    initrd  /casper/initrd
}

menuentry "Install NOVA OS (autoinstall, debug shell)" {
    set gfxpayload=keep
    linux   /casper/vmlinuz quiet autoinstall ds=nocloud\;s=/cdrom/nocloud/ console=ttyS0,115200n8 debug-initrd ---
    initrd  /casper/initrd
}
"""

# ─── Logging ───────────────────────────────────────────────────────────────────


class Logger:
    PREFIX = "[NOVA-ISO]"

    @classmethod
    def info(cls, msg: str) -> None:
        print(f"\033[0;34m{cls.PREFIX}\033[0m {msg}")

    @classmethod
    def ok(cls, msg: str) -> None:
        print(f"\033[0;32m{cls.PREFIX}\033[0m {msg}")

    @classmethod
    def warn(cls, msg: str) -> None:
        print(f"\033[1;33m{cls.PREFIX}\033[0m {msg}", file=sys.stderr)

    @classmethod
    def error(cls, msg: str) -> None:
        print(f"\033[0;31m{cls.PREFIX}\033[0m {msg}", file=sys.stderr)


# ─── Helpers ───────────────────────────────────────────────────────────────────


def run(cmd: list[str], cwd: Optional[Path] = None, check: bool = True) -> subprocess.CompletedProcess:
    """Run a shell command with logging."""
    Logger.info(f"Running: {' '.join(cmd)}")
    return subprocess.run(cmd, cwd=cwd, check=check, capture_output=True, text=True)


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def download_file(url: str, dest: Path) -> None:
    """Download a file with progress."""
    Logger.info(f"Downloading {url}")
    Logger.info(f"Destination: {dest}")

    def report_hook(block_num: int, block_size: int, total_size: int) -> None:
        downloaded = block_num * block_size
        if total_size > 0:
            pct = min(100, downloaded * 100 / total_size)
            sys.stdout.write(f"\r  → {pct:.1f}% ({downloaded // (1024*1024)} MB / {total_size // (1024*1024)} MB)")
            sys.stdout.flush()

    urllib.request.urlretrieve(url, dest, reporthook=report_hook)
    sys.stdout.write("\n")
    Logger.ok("Download complete.")


# ─── ISO Builder Class ─────────────────────────────────────────────────────────


class NovaIsoBuilder:
    def __init__(
        self,
        work_dir: Path,
        output_iso: Path,
        cache_dir: Path,
        network_config: Optional[Path] = None,
        skip_download: bool = False,
        skip_checksum: bool = False,
    ):
        self.work_dir = work_dir.resolve()
        self.output_iso = output_iso.resolve()
        self.cache_dir = cache_dir.resolve()
        self.network_config = network_config.resolve() if network_config else None
        self.skip_download = skip_download
        self.skip_checksum = skip_checksum

        self.iso_path = self.cache_dir / ISO_FILENAME
        self.iso_mount = self.work_dir / "iso-mount"
        self.iso_new = self.work_dir / "iso-new"
        self.nocloud_dir = self.iso_new / "nocloud"
        self.payload_dir = self.iso_new / "nova-payload"

    # ─── Step 0: Prerequisites ─────────────────────────────────────────────────

    def check_prerequisites(self) -> None:
        """Verify required tools are installed."""
        required = ["xorriso", "isoinfo", "grub-mkrescue"]
        missing = []
        for tool in required:
            if shutil.which(tool) is None:
                missing.append(tool)
        if missing:
            Logger.error(f"Missing required tools: {', '.join(missing)}")
            Logger.info("Install with: sudo apt install -y xorriso isolinux grub-pc-bin mtools")
            sys.exit(1)
        Logger.ok("All prerequisites satisfied.")

    # ─── Step 1: Download ──────────────────────────────────────────────────────

    def download_iso(self) -> None:
        """Download the Ubuntu 26.04 server ISO."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        if self.skip_download and self.iso_path.exists():
            Logger.info("Skipping download — using cached ISO.")
            return

        download_file(ISO_URL, self.iso_path)

        if not self.skip_checksum:
            Logger.info("Verifying SHA-256 checksum...")
            try:
                sha256_data = urllib.request.urlopen(ISO_SHA256_URL, timeout=30).read().decode()
                expected_hash = sha256_data.strip().split()[0]
            except Exception as e:
                Logger.warn(f"Could not fetch checksum: {e}. Skipping verification.")
                return

            actual_hash = sha256_file(self.iso_path)
            if actual_hash != expected_hash:
                Logger.error("SHA-256 checksum mismatch!")
                Logger.error(f"Expected: {expected_hash}")
                Logger.error(f"Actual:   {actual_hash}")
                sys.exit(1)
            Logger.ok("Checksum verified.")

    # ─── Step 2: Extract ISO ───────────────────────────────────────────────────

    def extract_iso(self) -> None:
        """Extract the Ubuntu ISO contents."""
        Logger.info("Extracting ISO contents...")

        # Clean previous extraction
        if self.iso_new.exists():
            shutil.rmtree(self.iso_new)
        self.iso_new.mkdir(parents=True)

        # Mount and copy (more reliable than isoinfo for boot images)
        if self.iso_mount.exists():
            run(["sudo", "umount", str(self.iso_mount)], check=False)
            shutil.rmtree(self.iso_mount)
        self.iso_mount.mkdir(parents=True)

        # Prefer xorriso extraction: it reads the ISO image directly and
        # avoids kernel copy-offload bugs that can corrupt large files
        # (e.g. squashfs images) when copying from a loop-mounted iso9660 fs.
        xorriso_ok = False
        try:
            run([
                "xorriso", "-osirrox", "on",
                "-indev", str(self.iso_path),
                "-extract", "/", str(self.iso_new)
            ])
            run(["chmod", "-R", "u+w", str(self.iso_new)])
            xorriso_ok = True
        except subprocess.CalledProcessError:
            Logger.warn("xorriso extraction failed, trying mount-based copy...")

        if not xorriso_ok:
            try:
                run(["sudo", "mount", "-o", "loop,ro", str(self.iso_path), str(self.iso_mount)])
                # Use rsync --whole-file to avoid copy_file_range/splice corruption
                # from iso9660 that plain cp can trigger on large files.
                run([
                    "rsync", "-a", "--whole-file",
                    f"{self.iso_mount}/", str(self.iso_new) + "/"
                ])
                run(["sudo", "umount", str(self.iso_mount)])
                run(["sudo", "chown", "-R", f"{os.getuid()}:{os.getgid()}", str(self.iso_new)])
                run(["chmod", "-R", "u+w", str(self.iso_new)])
            except subprocess.CalledProcessError as e:
                Logger.error(f"ISO extraction failed: {e}")
                sys.exit(1)

        Logger.ok(f"ISO extracted to {self.iso_new}")

    # ─── Step 3: Inject Nocloud Data ───────────────────────────────────────────

    def inject_nocloud(self) -> None:
        """Copy autoinstall/user-data/meta-data into the ISO."""
        Logger.info("Injecting nocloud autoinstall data...")

        self.nocloud_dir.mkdir(parents=True, exist_ok=True)

        script_dir = Path(__file__).parent.resolve()

        # user-data (contains embedded autoinstall)
        user_data_src = script_dir / "user-data"
        if not user_data_src.exists():
            Logger.error(f"user-data not found at {user_data_src}")
            sys.exit(1)
        shutil.copy2(user_data_src, self.nocloud_dir / "user-data")

        # meta-data
        meta_data_src = script_dir / "meta-data"
        if meta_data_src.exists():
            shutil.copy2(meta_data_src, self.nocloud_dir / "meta-data")
        else:
            (self.nocloud_dir / "meta-data").write_text(
                "instance-id: nova-os-001\nlocal-hostname: nova-os\n"
            )

        # Optional network-config
        if self.network_config and self.network_config.exists():
            shutil.copy2(self.network_config, self.nocloud_dir / "network-config")
            Logger.info(f"Custom network config injected: {self.network_config}")

        Logger.ok("Nocloud data injected.")

    # ─── Step 4: Inject NOVA Payload ───────────────────────────────────────────

    def inject_payload(self) -> None:
        """Copy NOVA OS source tree into the ISO as /nova-payload."""
        Logger.info("Injecting NOVA OS payload...")

        script_dir = Path(__file__).parent.resolve()
        project_root = script_dir.parent.resolve()

        if self.payload_dir.exists():
            shutil.rmtree(self.payload_dir)
        self.payload_dir.mkdir(parents=True)

        # Copy directories
        for dirname in NOVA_PAYLOAD_DIRS:
            src = project_root / dirname
            if src.exists():
                dest = self.payload_dir / dirname
                if src.is_dir():
                    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(
                        "__pycache__", "*.pyc", ".git", ".pytest_cache",
                        ".ruff_cache", "*.egg-info", ".coverage", "node_modules"
                    ))
                else:
                    shutil.copy2(src, dest)
                Logger.info(f"  Copied {dirname}/")
            else:
                Logger.warn(f"  Source not found: {src}")

        # Copy individual files
        for filename in NOVA_PAYLOAD_FILES:
            src = project_root / filename
            if src.exists():
                shutil.copy2(src, self.payload_dir / filename)
                Logger.info(f"  Copied {filename}")
            else:
                Logger.warn(f"  Source not found: {src}")

        # Copy ISO-builder-specific runtime helpers that live outside the
        # project root (nova-firstboot, nova-model-pull, nova-installer.sh).
        iso_builder_dir = script_dir
        iso_bin = iso_builder_dir / "bin"
        if iso_bin.exists():
            shutil.copytree(iso_bin, self.payload_dir / "bin", dirs_exist_ok=True)
            Logger.info("  Copied iso-builder/bin/")
        iso_installer = iso_builder_dir / "scripts" / "nova-installer.sh"
        if iso_installer.exists():
            (self.payload_dir / "scripts").mkdir(parents=True, exist_ok=True)
            shutil.copy2(iso_installer, self.payload_dir / "scripts" / "nova-installer.sh")
            Logger.info("  Copied iso-builder/scripts/nova-installer.sh")

        # Ensure installer scripts are executable
        scripts_dir = self.payload_dir / "scripts"
        if scripts_dir.exists():
            for f in scripts_dir.iterdir():
                if f.suffix == ".sh":
                    f.chmod(f.stat().st_mode | 0o111)

        bin_dir = self.payload_dir / "bin"
        if bin_dir.exists():
            for f in bin_dir.iterdir():
                f.chmod(f.stat().st_mode | 0o111)

        # Write a manifest for debugging
        manifest = {
            "nova_os_version": "0.1.0",
            "ubuntu_base": UBUNTU_VERSION,
            "build_date": subprocess.check_output(["date", "-u", "+%Y-%m-%dT%H:%M:%SZ"]).decode().strip(),
            "payload_dirs": NOVA_PAYLOAD_DIRS,
            "payload_files": NOVA_PAYLOAD_FILES,
        }
        (self.payload_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))

        Logger.ok("NOVA OS payload injected.")

    # ─── Step 5: Modify GRUB ───────────────────────────────────────────────────

    def modify_grub(self) -> None:
        """Add NOVA OS autoinstall entries to GRUB."""
        Logger.info("Modifying GRUB configuration...")

        grub_cfg = self.iso_new / "boot" / "grub" / "grub.cfg"
        if not grub_cfg.exists():
            # Try alternate path
            grub_cfg = self.iso_new / "grub" / "grub.cfg"

        if not grub_cfg.exists():
            Logger.warn("GRUB config not found at expected path; skipping GRUB modification.")
            Logger.info("You may need to manually select the autoinstall kernel options.")
            return

        original = grub_cfg.read_text()

        # Prepend NOVA menu entries after any existing menuentry blocks or at top
        # We insert before the first 'menuentry' or at the end if none exists
        if "menuentry" in original:
            # Insert before first menuentry
            insert_point = original.find("menuentry")
            new_content = original[:insert_point] + GRUB_MENU_ENTRY + "\n" + original[insert_point:]
        else:
            new_content = original + "\n" + GRUB_MENU_ENTRY

        grub_cfg.write_text(new_content)

        # Ubuntu 26.04 Server ISOs contain a stray `grub_platform` token that
        # GRUB interprets as an unknown command, breaking auto-boot in some
        # BIOS/QEMU configurations. Remove it and shorten the timeout.
        cleaned = re.sub(r"^\s*grub_platform\s*$", "", grub_cfg.read_text(), flags=re.MULTILINE)
        cleaned = re.sub(r"^set timeout=\d+", "set timeout=10", cleaned, flags=re.MULTILINE)
        grub_cfg.write_text(cleaned)

        Logger.ok("GRUB configuration updated.")

    # ─── Step 6: Repack ISO ────────────────────────────────────────────────────

    def repack_iso(self) -> None:
        """Create the bootable NOVA OS installer ISO."""
        Logger.info("Repacking ISO...")

        # Gather original ISO metadata using isoinfo
        iso_info = {}
        try:
            result = run(["isoinfo", "-d", "-i", str(self.iso_path)], check=False)
            for line in result.stdout.splitlines():
                if ":" in line:
                    key, val = line.split(":", 1)
                    iso_info[key.strip()] = val.strip()
        except Exception as e:
            Logger.warn(f"Could not read original ISO metadata: {e}")

        # Determine volume ID
        vol_id = iso_info.get("Volume id", "NOVA-OS-26-04")
        if not vol_id or vol_id == "Volume id":
            vol_id = "NOVA-OS-26-04"

        # Update md5sum.txt so casper-md5check passes after our modifications
        md5sum_file = self.iso_new / "md5sum.txt"
        if md5sum_file.exists():
            Logger.info("Updating md5sum.txt...")
            run([
                "bash", "-c",
                f"cd {self.iso_new} && find . -type f "
                f"-not -path './md5sum.txt' -not -path './boot.catalog' "
                f"-exec md5sum {{}} + > md5sum.txt"
            ], check=False)

        # Build xorriso command
        # Detect the boot images present in this Ubuntu ISO layout.
        output_path = str(self.output_iso)
        new_dir = str(self.iso_new)

        # Possible BIOS/EFI boot images across Ubuntu releases
        boot_files = {
            "isolinux_bin": [
                self.iso_new / "isolinux" / "isolinux.bin",
            ],
            "isohdpfx": [
                self.iso_new / "isolinux" / "isohdpfx.bin",
            ],
            "eltorito_img": [
                self.iso_new / "boot" / "grub" / "i386-pc" / "eltorito.img",
                self.iso_new / "boot" / "grub" / "eltorito.img",
            ],
            "efi_img": [
                self.iso_new / "boot" / "grub" / "efi.img",
                self.iso_new / "EFI" / "boot" / "bootx64.efi",
            ],
        }

        def find_first(paths: list[Path]) -> Optional[Path]:
            for p in paths:
                if p.exists():
                    return p
            return None

        isolinux_bin = find_first(boot_files["isolinux_bin"])
        isohdpfx = find_first(boot_files["isohdpfx"])
        eltorito_img = find_first(boot_files["eltorito_img"])
        efi_img = find_first(boot_files["efi_img"])

        if not isolinux_bin and not eltorito_img and not efi_img:
            Logger.error("No BIOS or EFI boot image found. Cannot repack.")
            sys.exit(1)

        cmd: list[str] = [
            "xorriso",
            "-as", "mkisofs",
            "-r",
            "-V", vol_id,
            "-J", "-joliet-long",
        ]

        if isolinux_bin and isohdpfx:
            cmd += [
                "-isohybrid-mbr", str(isohdpfx),
                "-c", "isolinux/boot.cat",
                "-b", str(isolinux_bin.relative_to(self.iso_new)),
                "-no-emul-boot",
                "-boot-load-size", "4",
                "-boot-info-table",
            ]
        elif eltorito_img:
            cmd += [
                "-c", "boot.catalog",
                "-b", str(eltorito_img.relative_to(self.iso_new)),
                "-no-emul-boot",
                "-boot-load-size", "4",
                "-boot-info-table",
            ]

        if efi_img:
            cmd += [
                "-eltorito-alt-boot",
                "-e", str(efi_img.relative_to(self.iso_new)),
                "-no-emul-boot",
                "-isohybrid-gpt-basdat",
            ]

        cmd += ["-o", output_path, new_dir]

        try:
            run(cmd)
        except subprocess.CalledProcessError as e:
            Logger.error(f"ISO repacking failed: {e}")
            Logger.error(f"stdout: {e.stdout}")
            Logger.error(f"stderr: {e.stderr}")
            sys.exit(1)

        # Set permissions
        os.chmod(output_path, 0o644)

        Logger.ok(f"NOVA OS ISO created: {output_path}")
        size_mb = self.output_iso.stat().st_size / (1024 * 1024)
        Logger.info(f"ISO size: {size_mb:.1f} MB")

    # ─── Main Pipeline ─────────────────────────────────────────────────────────

    def build(self) -> None:
        """Run the full ISO build pipeline."""
        Logger.info("=" * 60)
        Logger.info("NOVA OS ISO Builder")
        Logger.info(f"Ubuntu base: {UBUNTU_VERSION} LTS")
        Logger.info(f"Output: {self.output_iso}")
        Logger.info("=" * 60)

        self.check_prerequisites()
        self.download_iso()
        self.extract_iso()
        self.inject_nocloud()
        self.inject_payload()
        self.modify_grub()
        self.repack_iso()

        Logger.ok("Build complete!")
        Logger.info("")
        Logger.info("Next steps:")
        Logger.info(f"  1. Flash to USB:  sudo dd if={self.output_iso} of=/dev/sdX bs=4M status=progress")
        Logger.info("  2. Boot target machine from USB")
        Logger.info("  3. Select 'Install NOVA OS (autoinstall)' from GRUB menu")
        Logger.info("")
        Logger.info("The installer will:")
        Logger.info("  - Partition the disk automatically")
        Logger.info("  - Install Ubuntu 26.04 + NOVA packages")
        Logger.info("  - On first boot: configure NVIDIA, Ollama, Hyprland, NOVA services")
        Logger.info("  - On second boot: download AI models (~80 GB) in background")


# ─── CLI ───────────────────────────────────────────────────────────────────────


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a bootable NOVA OS installer ISO from Ubuntu 26.04 LTS",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s                          # Build nova-os-installer.iso
  %(prog)s --output ./my-nova.iso   # Custom output path
  %(prog)s --skip-download          # Re-use cached Ubuntu ISO
  %(prog)s --network-config net.yaml # Custom network config
        """,
    )
    parser.add_argument(
        "-o", "--output",
        default="nova-os-installer.iso",
        help="Output ISO filename (default: nova-os-installer.iso)",
    )
    parser.add_argument(
        "-w", "--work-dir",
        default="./work",
        help="Working directory for extraction (default: ./work)",
    )
    parser.add_argument(
        "-c", "--cache-dir",
        default="./cache",
        help="Cache directory for downloaded ISO (default: ./cache)",
    )
    parser.add_argument(
        "--network-config",
        type=Path,
        default=None,
        help="Path to custom cloud-init network-config YAML",
    )
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Skip ISO download if cached file exists",
    )
    parser.add_argument(
        "--skip-checksum",
        action="store_true",
        help="Skip SHA-256 checksum verification",
    )
    parser.add_argument(
        "--ubuntu-url",
        default=ISO_URL,
        help="Override the default Ubuntu ISO download URL",
    )
    parser.add_argument(
        "--ubuntu-version",
        default=UBUNTU_VERSION,
        help="Ubuntu version string (default: 26.04)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    # Override globals if requested
    global ISO_URL, ISO_SHA256_URL, ISO_FILENAME, UBUNTU_VERSION
    if args.ubuntu_url != ISO_URL:
        ISO_URL = args.ubuntu_url
        ISO_SHA256_URL = ISO_URL + ".sha256"
        ISO_FILENAME = Path(ISO_URL).name
    if args.ubuntu_version != UBUNTU_VERSION:
        UBUNTU_VERSION = args.ubuntu_version

    builder = NovaIsoBuilder(
        work_dir=Path(args.work_dir),
        output_iso=Path(args.output),
        cache_dir=Path(args.cache_dir),
        network_config=args.network_config,
        skip_download=args.skip_download,
        skip_checksum=args.skip_checksum,
    )

    try:
        builder.build()
        return 0
    except KeyboardInterrupt:
        Logger.warn("Build interrupted by user.")
        return 130
    except Exception as e:
        Logger.error(f"Build failed: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
