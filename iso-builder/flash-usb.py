#!/usr/bin/env python3
"""
flash-usb.py — NOVA OS USB Flash Tool
======================================
Safely flashes a NOVA OS ISO to a USB drive with validation,
progress tracking, and device safety checks.

Usage:
    sudo python3 flash-usb.py --iso nova-os-installer.iso --device /dev/sdX
    sudo python3 flash-usb.py --iso nova-os-installer.iso --list    # List devices
    sudo python3 flash-usb.py --iso nova-os-installer.iso --verify  # Verify flash

Requires: Python 3.8+, root privileges for block device access.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

# ─── Constants ─────────────────────────────────────────────────────────────────

BLOCK_SIZE = 4 * 1024 * 1024  # 4 MiB
MIN_USB_SIZE_GB = 8
SUPPORTED_FS = {"vfat", "exfat", "ext4", "ntfs"}

# ─── Logging ───────────────────────────────────────────────────────────────────


class Colors:
    BLUE = "\033[0;34m"
    GREEN = "\033[0;32m"
    YELLOW = "\033[1;33m"
    RED = "\033[0;31m"
    CYAN = "\033[0;36m"
    NC = "\033[0m"


def info(msg: str) -> None:
    print(f"{Colors.BLUE}[NOVA-USB]{Colors.NC} {msg}")


def ok(msg: str) -> None:
    print(f"{Colors.GREEN}[NOVA-USB]{Colors.NC} {msg}")


def warn(msg: str) -> None:
    print(f"{Colors.YELLOW}[NOVA-USB]{Colors.NC} {msg}", file=sys.stderr)


def error(msg: str) -> None:
    print(f"{Colors.RED}[NOVA-USB]{Colors.NC} {msg}", file=sys.stderr)


# ─── Device Discovery ──────────────────────────────────────────────────────────


def list_removable_devices() -> list[dict]:
    """Discover removable block devices suitable for USB flashing."""
    devices = []

    # Method 1: lsblk JSON output (modern, reliable)
    try:
        result = subprocess.run(
            ["lsblk", "-J", "-o", "NAME,SIZE,TYPE,RM,MODEL,VENDOR,MOUNTPOINT"],
            capture_output=True, text=True, check=True,
        )
        import json
        data = json.loads(result.stdout)
        for device in data.get("blockdevices", []):
            if device.get("type") != "disk":
                continue
            rm = device.get("rm", False)
            if not rm and rm != "1" and rm != True:
                continue
            size_str = device.get("size", "0")
            size_gb = _parse_size_gb(size_str)
            if size_gb < MIN_USB_SIZE_GB:
                continue
            devices.append({
                "device": f"/dev/{device['name']}",
                "size": size_str,
                "size_gb": size_gb,
                "model": device.get("model", "Unknown"),
                "vendor": device.get("vendor", ""),
                "mountpoints": [m for m in (device.get("mountpoints") or []) if m],
            })
    except (subprocess.CalledProcessError, json.JSONDecodeError) as e:
        warn(f"lsblk discovery failed: {e}")

    # Method 2: /sys/class/block fallback
    if not devices:
        devices = _discover_via_sys()

    return sorted(devices, key=lambda d: d["device"])


def _parse_size_gb(size_str: str) -> float:
    """Convert lsblk size string to GB."""
    size_str = size_str.strip().upper()
    match = re.match(r"([0-9.]+)\s*([KMGTPE]?)B?", size_str)
    if not match:
        return 0.0
    val, unit = match.groups()
    val = float(val)
    multipliers = {"": 1e-9, "K": 1e-6, "M": 1e-3, "G": 1.0, "T": 1000.0, "P": 1e6, "E": 1e9}
    return val * multipliers.get(unit, 1e-9)


def _discover_via_sys() -> list[dict]:
    """Fallback device discovery via /sys/class/block."""
    devices = []
    sys_block = Path("/sys/class/block")
    if not sys_block.exists():
        return devices

    for entry in sys_block.iterdir():
        if not entry.is_symlink():
            continue
        name = entry.name
        # Skip partitions (names ending with digits)
        if re.search(r"\d+$", name):
            continue
        # Skip loop, ram, zram devices
        if name.startswith(("loop", "ram", "zram", "dm-")):
            continue

        # Check removable flag
        removable_file = entry / "removable"
        if removable_file.exists():
            try:
                is_removable = int(removable_file.read_text().strip()) == 1
            except ValueError:
                is_removable = False
        else:
            is_removable = False

        if not is_removable:
            continue

        # Get size
        size_file = entry / "size"
        size_bytes = 0
        if size_file.exists():
            try:
                size_bytes = int(size_file.read_text().strip()) * 512
            except ValueError:
                pass

        size_gb = size_bytes / (1024 ** 3)
        if size_gb < MIN_USB_SIZE_GB:
            continue

        # Get model
        model_file = entry / "device" / "model"
        model = ""
        if model_file.exists():
            model = model_file.read_text().strip()

        # Get vendor
        vendor_file = entry / "device" / "vendor"
        vendor = ""
        if vendor_file.exists():
            vendor = vendor_file.read_text().strip()

        devices.append({
            "device": f"/dev/{name}",
            "size": f"{size_gb:.1f}G",
            "size_gb": size_gb,
            "model": model,
            "vendor": vendor,
            "mountpoints": [],
        })

    return devices


def print_device_table(devices: list[dict]) -> None:
    """Print a formatted table of removable devices."""
    if not devices:
        warn("No removable USB devices found. Insert a USB drive and try again.")
        return

    print(f"\n{Colors.CYAN}Available Removable USB Devices:{Colors.NC}")
    print("-" * 70)
    print(f"{'Device':<12} {'Size':<10} {'Model':<40}")
    print("-" * 70)
    for d in devices:
        model = f"{d['vendor']} {d['model']}".strip() or "Unknown"
        model = model[:38]
        mount_info = ""
        if d.get("mountpoints"):
            mount_info = f" [mounted: {', '.join(d['mountpoints'])}]"
        print(f"{d['device']:<12} {d['size']:<10} {model:<40}{Colors.YELLOW}{mount_info}{Colors.NC}")
    print("-" * 70)
    print()


# ─── Safety Checks ─────────────────────────────────────────────────────────────


def is_system_device(device: str) -> bool:
    """Check if device is a system disk (root, boot, etc.)."""
    # Check if device or any partition is mounted at / or /boot
    try:
        result = subprocess.run(
            ["findmnt", "-n", "-o", "SOURCE"],
            capture_output=True, text=True, check=False,
        )
        mounted = result.stdout.strip().split("\n")
        base = Path(device).name
        for m in mounted:
            m_base = Path(m).name
            if m_base == base or m_base.startswith(base):
                # Check mountpoint
                mp_result = subprocess.run(
                    ["findmnt", "-n", "-o", "TARGET", m],
                    capture_output=True, text=True, check=False,
                )
                mp = mp_result.stdout.strip()
                if mp in ("/", "/boot", "/boot/efi", "/home"):
                    return True
    except FileNotFoundError:
        pass
    return False


def confirm_device(device: str, iso_size: int) -> bool:
    """Interactive confirmation before destructive write."""
    device_path = Path(device)
    if not device_path.exists():
        error(f"Device {device} does not exist.")
        return False

    if is_system_device(device):
        error(f"REFUSING TO FLASH: {device} appears to be a system disk!")
        error("This would destroy your operating system. Aborting.")
        return False

    # Check device size
    try:
        size_bytes = os.path.getsize(device)
        size_gb = size_bytes / (1024 ** 3)
        iso_gb = iso_size / (1024 ** 3)
        if size_gb < iso_gb:
            error(f"USB device ({size_gb:.1f} GB) is smaller than ISO ({iso_gb:.1f} GB).")
            return False
    except OSError:
        pass

    print()
    print(f"{Colors.RED}{'='*60}{Colors.NC}")
    print(f"{Colors.RED}  WARNING: DESTRUCTIVE OPERATION{Colors.NC}")
    print(f"{Colors.RED}{'='*60}{Colors.NC}")
    print(f"  Target device: {Colors.YELLOW}{device}{Colors.NC}")
    print(f"  ISO file:      {Colors.YELLOW}{iso_size / (1024**3):.1f} GB{Colors.NC}")
    print()
    print(f"  All data on {device} will be {Colors.RED}PERMANENTLY ERASED{Colors.NC}.")
    print()

    response = input(f"  Type the device name ({device}) to confirm: ")
    if response.strip() != device:
        error("Confirmation failed. Aborting.")
        return False

    return True


# ─── Flashing ──────────────────────────────────────────────────────────────────


def unmount_device(device: str) -> None:
    """Unmount all partitions of the target device."""
    try:
        result = subprocess.run(
            ["lsblk", "-n", "-o", "MOUNTPOINT", device],
            capture_output=True, text=True, check=False,
        )
        mountpoints = [m.strip() for m in result.stdout.strip().split("\n") if m.strip()]
        for mp in mountpoints:
            info(f"Unmounting {mp}...")
            subprocess.run(["umount", mp], check=False)
    except FileNotFoundError:
        pass


def flash_iso(iso_path: Path, device: str, progress: bool = True) -> None:
    """Flash ISO to USB device using dd with progress."""
    iso_size = iso_path.stat().st_size
    info(f"Flashing {iso_path.name} ({iso_size / (1024**3):.1f} GB) to {device}")

    # Use dd with status=progress if available
    dd_args = ["dd", f"if={iso_path}", f"of={device}", f"bs={BLOCK_SIZE}"]
    if progress and shutil.which("pv"):
        # pv shows better progress
        info("Using pv for progress display...")
        cmd = f"pv -ptebar {iso_path} | dd of={device} bs={BLOCK_SIZE}"
        subprocess.run(cmd, shell=True, check=True)
    else:
        dd_args.append("status=progress")
        info("Flashing... (this may take 5-30 minutes)")
        subprocess.run(dd_args, check=True)

    # Sync to ensure all data is written
    info("Syncing...")
    subprocess.run(["sync"], check=True)

    ok(f"Flash complete: {device}")


def verify_flash(iso_path: Path, device: str) -> bool:
    """Verify flashed USB by comparing ISO and device checksums."""
    info("Verifying flash integrity...")
    iso_size = iso_path.stat().st_size

    # Read ISO hash
    iso_hash = hashlib.sha256()
    with open(iso_path, "rb") as f:
        while chunk := f.read(BLOCK_SIZE):
            iso_hash.update(chunk)
    iso_digest = iso_hash.hexdigest()

    # Read device hash (same number of bytes)
    dev_hash = hashlib.sha256()
    bytes_read = 0
    with open(device, "rb") as f:
        while bytes_read < iso_size:
            to_read = min(BLOCK_SIZE, iso_size - bytes_read)
            chunk = f.read(to_read)
            if not chunk:
                break
            dev_hash.update(chunk)
            bytes_read += len(chunk)

    dev_digest = dev_hash.hexdigest()

    if iso_digest == dev_digest:
        ok("Verification passed — USB flash is bit-perfect.")
        return True
    else:
        error("Verification FAILED — USB flash is corrupted!")
        error(f"  ISO digest:  {iso_digest}")
        error(f"  USB digest:  {dev_digest}")
        return False


# ─── Main ──────────────────────────────────────────────────────────────────────


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Flash a NOVA OS ISO to a USB drive safely",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  sudo %(prog)s --iso nova-os-installer.iso --device /dev/sdb
  sudo %(prog)s --list                              # List removable devices
  sudo %(prog)s --iso nova-os.iso --device /dev/sdb --verify
        """,
    )
    parser.add_argument("-i", "--iso", type=Path, help="Path to NOVA OS ISO file")
    parser.add_argument("-d", "--device", help="Target USB block device (e.g. /dev/sdb)")
    parser.add_argument("-l", "--list", action="store_true", help="List removable USB devices and exit")
    parser.add_argument("-v", "--verify", action="store_true", help="Verify flash after writing")
    parser.add_argument("--no-verify", action="store_true", help="Skip verification (faster)")
    parser.add_argument("--no-progress", action="store_true", help="Disable progress output")
    parser.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompt (DANGEROUS)")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    # List mode
    if args.list:
        devices = list_removable_devices()
        print_device_table(devices)
        return 0

    # Validate required args
    if not args.iso:
        error("--iso is required (unless using --list)")
        return 1
    if not args.device:
        error("--device is required (unless using --list)")
        return 1

    iso_path = args.iso.resolve()
    if not iso_path.exists():
        error(f"ISO file not found: {iso_path}")
        return 1

    device = args.device
    if not device.startswith("/dev/"):
        error(f"Device must be an absolute /dev/ path: {device}")
        return 1

    # Root check
    if os.geteuid() != 0:
        error("This tool must be run as root (sudo).")
        error(f"Run: sudo python3 {sys.argv[0]} --iso {iso_path} --device {device}")
        return 1

    # Unmount before flash
    unmount_device(device)

    # Confirmation
    if not args.yes:
        if not confirm_device(device, iso_path.stat().st_size):
            return 1

    # Flash
    try:
        flash_iso(iso_path, device, progress=not args.no_progress)
    except subprocess.CalledProcessError as e:
        error(f"Flash failed: {e}")
        return 1
    except KeyboardInterrupt:
        warn("Flash interrupted. USB may be partially written.")
        return 130

    # Verify
    if args.verify and not args.no_verify:
        if not verify_flash(iso_path, device):
            return 1

    # Success message
    print()
    ok("=" * 60)
    ok("  NOVA OS USB drive ready!")
    ok("=" * 60)
    print()
    info("Next steps:")
    info("  1. Eject the USB drive safely")
    info("  2. Insert it into your target machine")
    info("  3. Boot from USB (usually F12, F2, or Del during startup)")
    info("  4. Select 'Install NOVA OS (autoinstall)' from the GRUB menu")
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())
