#!/usr/bin/env python3
"""
validate-config.py — NOVA OS Autoinstall Config Validator
===========================================================
Validates the autoinstall YAML, user-data, meta-data, and network-config
files for structural correctness, required keys, and Ubuntu 26.04
compatibility.

Usage:
    python3 validate-config.py [file_or_directory]

Exit codes:
    0 — All validations passed
    1 — One or more validation errors found
    2 — File not found or unreadable
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:
    print("ERROR: PyYAML is required. Install with: pip install pyyaml", file=sys.stderr)
    sys.exit(1)


# ─── Constants ─────────────────────────────────────────────────────────────────

REQUIRED_AUTOINSTALL_KEYS = {
    "version",
    "identity",
    "storage",
    "locale",
}

REQUIRED_IDENTITY_KEYS = {
    "realname",
    "username",
    "password",
}

VALID_LOCALES = {
    "en_US.UTF-8", "C.UTF-8", "en_GB.UTF-8",
    "de_DE.UTF-8", "fr_FR.UTF-8", "es_ES.UTF-8",
    "ja_JP.UTF-8", "zh_CN.UTF-8", "ko_KR.UTF-8",
}

VALID_UPDATE_POLICIES = {"all", "security", "none"}

VALID_STORAGE_LAYOUTS = {"direct", "lvm", "zfs", "raid", "manual"}

NOVA_REQUIRED_PACKAGES = {
    "python3.12",
    "python3.12-venv",
    "python3-pip",
    "git",
    "curl",
    "wget",
    "pipewire",
    "libgtk-4-dev",
    "nvidia-driver-570",
    "greetd",
}

# ─── Validator Classes ─────────────────────────────────────────────────────────


class ValidationResult:
    def __init__(self, name: str):
        self.name = name
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.info: list[str] = []

    def add_error(self, msg: str) -> None:
        self.errors.append(msg)

    def add_warning(self, msg: str) -> None:
        self.warnings.append(msg)

    def add_info(self, msg: str) -> None:
        self.info.append(msg)

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0

    def report(self) -> str:
        lines = [f"\n{'='*60}", f"  Validation: {self.name}", f"{'='*60}"]

        if self.info:
            lines.append("  INFO:")
            for m in self.info:
                lines.append(f"    • {m}")

        if self.warnings:
            lines.append("  WARNINGS:")
            for m in self.warnings:
                lines.append(f"    ⚠ {m}")

        if self.errors:
            lines.append("  ERRORS:")
            for m in self.errors:
                lines.append(f"    ✗ {m}")

        if self.is_valid and not self.warnings:
            lines.append("  ✓ PASSED")
        elif self.is_valid:
            lines.append("  ✓ PASSED (with warnings)")
        else:
            lines.append("  ✗ FAILED")

        return "\n".join(lines)


class AutoinstallValidator:
    """Validate a Subiquity autoinstall configuration (schema v2)."""

    def __init__(self, data: dict[str, Any]):
        self.data = data
        self.result = ValidationResult("autoinstall.yaml")

    def validate(self) -> ValidationResult:
        self._check_version()
        self._check_required_keys()
        self._check_identity()
        self._check_storage()
        self._check_locale()
        self._check_network()
        self._check_packages()
        self._check_late_commands()
        self._check_error_handling()
        return self.result

    def _check_version(self) -> None:
        version = self.data.get("version")
        if version is None:
            self.result.add_error("Missing 'version' key")
        elif version != 2:
            self.result.add_warning(f"Expected version: 2, found: {version}")

    def _check_required_keys(self) -> None:
        missing = REQUIRED_AUTOINSTALL_KEYS - set(self.data.keys())
        if missing:
            self.result.add_error(f"Missing required top-level keys: {', '.join(sorted(missing))}")

    def _check_identity(self) -> None:
        identity = self.data.get("identity")
        if not isinstance(identity, dict):
            self.result.add_error("'identity' must be a dictionary")
            return

        missing = REQUIRED_IDENTITY_KEYS - set(identity.keys())
        if missing:
            self.result.add_error(f"Missing identity keys: {', '.join(sorted(missing))}")

        username = identity.get("username", "")
        if not username:
            self.result.add_error("Identity 'username' is empty")
        elif not re.match(r"^[a-z_][a-z0-9_-]*$", username):
            self.result.add_warning(f"Username '{username}' may not be valid for Linux")

        password = identity.get("password", "")
        if not password:
            self.result.add_error("Identity 'password' is empty")
        elif password in ("nova", "password", "123456", "ubuntu"):
            self.result.add_warning("Password appears to be a default/weak value")
        elif not password.startswith(("$6$", "$5$", "$y$", "$gy$")):
            self.result.add_warning("Password does not appear to be hashed. Use 'openssl passwd -6'.")

    def _check_storage(self) -> None:
        storage = self.data.get("storage")
        if not isinstance(storage, dict):
            self.result.add_error("'storage' must be a dictionary")
            return

        layout = storage.get("layout")
        if layout is None and "config" not in storage:
            self.result.add_error("Storage must specify either 'layout' or 'config'")
            return

        if isinstance(layout, dict):
            name = layout.get("name", "")
            if name not in VALID_STORAGE_LAYOUTS and name != "":
                self.result.add_warning(f"Unknown storage layout: '{name}'")
            if name == "direct":
                self.result.add_info("Using direct partitioning (single disk)")
            elif name == "lvm":
                self.result.add_info("Using LVM partitioning")
            elif name == "zfs":
                self.result.add_info("Using ZFS partitioning")

    def _check_locale(self) -> None:
        locale = self.data.get("locale", "")
        if not locale:
            self.result.add_error("'locale' is not specified")
        elif locale not in VALID_LOCALES:
            self.result.add_info(f"Locale '{locale}' is not in the common list, but may be valid")

        keyboard = self.data.get("keyboard")
        if isinstance(keyboard, dict):
            layout = keyboard.get("layout", "")
            if not layout:
                self.result.add_warning("Keyboard layout not specified")

    def _check_network(self) -> None:
        network = self.data.get("network")
        if network is None:
            self.result.add_info("No network config specified; will use DHCP defaults")
            return
        if not isinstance(network, dict):
            self.result.add_warning("'network' should be a dictionary (cloud-init v2 format)")

    def _check_packages(self) -> None:
        packages = self.data.get("packages", [])
        if not isinstance(packages, list):
            self.result.add_error("'packages' must be a list")
            return

        pkg_set = set(str(p) for p in packages)
        missing_nova = NOVA_REQUIRED_PACKAGES - pkg_set
        if missing_nova:
            self.result.add_warning(
                f"Recommended NOVA packages missing: {', '.join(sorted(missing_nova))}"
            )

        self.result.add_info(f"Package list contains {len(packages)} entries")

    def _check_late_commands(self) -> None:
        commands = self.data.get("late-commands", [])
        if not isinstance(commands, list):
            self.result.add_error("'late-commands' must be a list")
            return

        if not commands:
            self.result.add_warning("No late-commands specified. NOVA payload will not be injected.")
            return

        # Check for payload injection
        has_payload_copy = any("nova-payload" in str(cmd) for cmd in commands)
        if not has_payload_copy:
            self.result.add_warning(
                "late-commands do not appear to copy nova-payload. "
                "First-boot NOVA setup may fail."
            )

        # Check for first-boot flag
        has_flag = any("first-boot" in str(cmd) for cmd in commands)
        if not has_flag:
            self.result.add_warning(
                "No first-boot flag created in late-commands."
            )

    def _check_error_handling(self) -> None:
        error_handling = self.data.get("error-handling")
        if error_handling is None:
            self.result.add_info("No error-handling config; defaults will be used")


class UserDataValidator:
    """Validate cloud-init user-data containing embedded autoinstall."""

    def __init__(self, data: dict[str, Any]):
        self.data = data
        self.result = ValidationResult("user-data")

    def validate(self) -> ValidationResult:
        if "autoinstall" not in self.data:
            self.result.add_error("Missing 'autoinstall' key in user-data")
            return self.result

        autoinstall = self.data["autoinstall"]
        if not isinstance(autoinstall, dict):
            self.result.add_error("'autoinstall' in user-data must be a dictionary")
            return self.result

        # Delegate to autoinstall validator
        ai_validator = AutoinstallValidator(autoinstall)
        ai_result = ai_validator.validate()

        # Merge results
        self.result.errors.extend(ai_result.errors)
        self.result.warnings.extend(ai_result.warnings)
        self.result.info.extend(ai_result.info)

        # Check cloud-init specific keys
        if "runcmd" in self.data:
            runcmd = self.data["runcmd"]
            if isinstance(runcmd, list):
                has_firstboot = any("nova-firstboot" in str(cmd) for cmd in runcmd)
                if not has_firstboot:
                    self.result.add_warning(
                        "runcmd does not invoke nova-firstboot. "
                        "NOVA post-install may not run."
                    )
            else:
                self.result.add_error("'runcmd' must be a list")

        if "write_files" in self.data:
            wf = self.data["write_files"]
            if isinstance(wf, list):
                paths = {item.get("path", "") for item in wf if isinstance(item, dict)}
                if "/etc/systemd/system/nova-model-pull.service" not in paths:
                    self.result.add_info(
                        "nova-model-pull.service not in write_files. "
                        "Model pulls may need manual triggering."
                    )
            else:
                self.result.add_error("'write_files' must be a list")

        return self.result


class MetaDataValidator:
    """Validate cloud-init meta-data."""

    def __init__(self, data: dict[str, Any]):
        self.data = data
        self.result = ValidationResult("meta-data")

    def validate(self) -> ValidationResult:
        if "instance-id" not in self.data:
            self.result.add_error("Missing 'instance-id'")
        if "local-hostname" not in self.data:
            self.result.add_error("Missing 'local-hostname'")
        return self.result


class NetworkConfigValidator:
    """Validate cloud-init network-config (v2)."""

    def __init__(self, data: dict[str, Any]):
        self.data = data
        self.result = ValidationResult("network-config")

    def validate(self) -> ValidationResult:
        network = self.data.get("network")
        if network is None:
            self.result.add_error("Missing 'network' top-level key")
            return self.result
        if not isinstance(network, dict):
            self.result.add_error("'network' must be a dictionary")
            return self.result

        version = network.get("version")
        if version != 2:
            self.result.add_warning(f"Network config version should be 2, found: {version}")

        if "ethernets" not in network and "wifis" not in network and "bonds" not in network:
            self.result.add_warning("No network interfaces (ethernets/wifis/bonds) defined")

        return self.result


# ─── Main Logic ────────────────────────────────────────────────────────────────


def validate_file(path: Path) -> list[ValidationResult]:
    """Validate a single file and return a list of results."""
    results: list[ValidationResult] = []

    if not path.exists():
        result = ValidationResult(str(path))
        result.add_error("File not found")
        return [result]

    content = path.read_text()
    basename = path.name.lower()

    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError as e:
        result = ValidationResult(basename)
        result.add_error(f"YAML parse error: {e}")
        return [result]

    if data is None:
        result = ValidationResult(basename)
        result.add_error("File is empty or contains no YAML data")
        return [result]

    if basename == "autoinstall.yaml":
        validator = AutoinstallValidator(data)
        results.append(validator.validate())
    elif basename == "user-data":
        validator = UserDataValidator(data)
        results.append(validator.validate())
    elif basename == "meta-data":
        validator = MetaDataValidator(data)
        results.append(validator.validate())
    elif basename in ("network-config", "network_config"):
        validator = NetworkConfigValidator(data)
        results.append(validator.validate())
    else:
        # Generic YAML validation
        result = ValidationResult(basename)
        result.add_info("File is valid YAML")
        results.append(result)

    return results


def validate_directory(directory: Path) -> list[ValidationResult]:
    """Validate all known config files in a directory."""
    known_files = [
        "autoinstall.yaml",
        "user-data",
        "meta-data",
        "network-config",
    ]
    results: list[ValidationResult] = []

    for filename in known_files:
        filepath = directory / filename
        results.extend(validate_file(filepath))

    return results


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate NOVA OS autoinstall configuration files",
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="File or directory to validate (default: current directory)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings as errors",
    )
    args = parser.parse_args()

    target = Path(args.path).resolve()

    if target.is_file():
        results = validate_file(target)
    elif target.is_dir():
        results = validate_directory(target)
    else:
        print(f"ERROR: Path not found: {target}", file=sys.stderr)
        return 2

    total_errors = 0
    total_warnings = 0

    for result in results:
        print(result.report())
        total_errors += len(result.errors)
        total_warnings += len(result.warnings)

    print(f"\n{'='*60}")
    print(f"  Summary: {total_errors} errors, {total_warnings} warnings")
    print(f"{'='*60}")

    if total_errors > 0:
        return 1
    if args.strict and total_warnings > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
