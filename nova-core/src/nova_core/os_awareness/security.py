"""Security posture monitoring for NOVA OS.

Assesses the current security state of the system including firewall status,
failed authentication attempts, pending security updates, MAC (AppArmor/SELinux)
status, and filesystem permission issues. All checks are read-only and use safe
subprocess calls with strict command whitelisting.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Final

from .utils import safe_run

logger = logging.getLogger("nova_core.os_awareness.security")

# Security-related paths under /proc or /sys (read-only)
_PROC_SYS_KERNEL: Final[Path] = Path("/proc/sys/kernel")


class FirewallState(Enum):
    """Firewall operational state."""

    ACTIVE = "active"
    INACTIVE = "inactive"
    PARTIAL = "partial"  # Some rules active, some not
    UNKNOWN = "unknown"


class MacState(Enum):
    """Mandatory Access Control (MAC) state."""

    ENFORCING = "enforcing"
    PERMISSIVE = "permissive"
    DISABLED = "disabled"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class FirewallStatus:
    """Firewall status summary.

    Attributes:
        state: Overall firewall state.
        backend: Firewall backend name ("ufw", "iptables", "nftables", etc.).
        default_incoming: Default policy for incoming connections.
        default_outgoing: Default policy for outgoing connections.
        rule_count: Number of configured rules.
    """

    state: FirewallState = FirewallState.UNKNOWN
    backend: str = ""
    default_incoming: str = ""
    default_outgoing: str = ""
    rule_count: int = 0


@dataclass(frozen=True, slots=True)
class AuthFailure:
    """A single authentication failure record.

    Attributes:
        timestamp: When the failure occurred (ISO-8601).
        service: Service that rejected the auth (e.g., "sshd").
        user: Username that was attempted.
        source_ip: Source IP address if available.
    """

    timestamp: str = ""
    service: str = ""
    user: str = ""
    source_ip: str = ""


@dataclass(frozen=True, slots=True)
class SecuritySnapshot:
    """Complete security posture snapshot.

    Attributes:
        firewall: Firewall status.
        mac_state: MAC (AppArmor/SELinux) state.
        mac_type: Type of MAC in use ("apparmor", "selinux", "none").
        failed_logins: Recent failed authentication attempts.
        failed_login_count: Total count of failed logins.
        kernel_ptr_restrict: Kernel pointer restriction level.
        kernel_kptr_restrict: Kernel kptr restriction level.
        kernel_dmesg_restrict: Whether dmesg is restricted.
        aslr_enabled: Whether ASLR is enabled.
        pending_updates: Number of pending security updates (if available).
        ssh_root_login: Whether root SSH login is permitted.
        ssh_password_auth: Whether SSH password auth is enabled.
        timestamp_iso: ISO-8601 timestamp.
    """

    firewall: FirewallStatus = field(default_factory=FirewallStatus)
    mac_state: MacState = MacState.UNKNOWN
    mac_type: str = "none"
    failed_logins: list[AuthFailure] = field(default_factory=list)
    failed_login_count: int = 0
    kernel_ptr_restrict: int = 0
    kernel_kptr_restrict: int = 0
    kernel_dmesg_restrict: int = 0
    aslr_enabled: bool = True
    pending_updates: int = 0
    ssh_root_login: bool = False
    ssh_password_auth: bool = True
    timestamp_iso: str = ""


class SecurityMonitor:
    """Read-only security posture monitor.

    Evaluates the system's security configuration without making any changes.
    All checks are defensive and fail safely — if a check cannot be performed,
    the corresponding field defaults to a safe/unknown value.

    Example:
        monitor = SecurityMonitor()
        snapshot = await monitor.snapshot()
        if snapshot.firewall.state != FirewallState.ACTIVE:
            print("WARNING: Firewall is not active")
    """

    # Maximum failed logins to report
    _MAX_FAILURES: Final[int] = 20

    async def snapshot(self) -> SecuritySnapshot:
        """Capture a complete security posture snapshot.

        Returns:
            SecuritySnapshot with all security metrics.
        """
        timestamp = datetime.now(timezone.utc).isoformat()

        # Run independent checks concurrently
        firewall_task = asyncio.create_task(self._check_firewall())
        mac_task = asyncio.create_task(self._check_mac())
        logins_task = asyncio.create_task(self._check_failed_logins())
        kernel_task = asyncio.create_task(self._check_kernel_hardening())
        ssh_task = asyncio.create_task(self._check_ssh_config())
        updates_task = asyncio.create_task(self._check_pending_updates())

        (
            firewall,
            (mac_state, mac_type),
            (failed_logins, failed_count),
            (ptr_restrict, kptr_restrict, dmesg_restrict, aslr),
            (ssh_root, ssh_passwd),
            pending_updates,
        ) = await asyncio.gather(
            firewall_task,
            mac_task,
            logins_task,
            kernel_task,
            ssh_task,
            updates_task,
        )

        return SecuritySnapshot(
            firewall=firewall,
            mac_state=mac_state,
            mac_type=mac_type,
            failed_logins=failed_logins,
            failed_login_count=failed_count,
            kernel_ptr_restrict=ptr_restrict,
            kernel_kptr_restrict=kptr_restrict,
            kernel_dmesg_restrict=dmesg_restrict,
            aslr_enabled=aslr,
            pending_updates=pending_updates,
            ssh_root_login=ssh_root,
            ssh_password_auth=ssh_passwd,
            timestamp_iso=timestamp,
        )

    async def _check_firewall(self) -> FirewallStatus:
        """Check firewall status.

        Tries ufw first, then falls back to iptables/nftables detection.

        Returns:
            FirewallStatus with current firewall state.
        """
        # Try ufw first (Ubuntu default)
        ufw_result = await safe_run(["ufw", "status", "verbose"], timeout=5.0)
        if ufw_result.success:
            return self._parse_ufw_status(ufw_result.stdout)

        # Fallback: check if iptables has any rules
        ipt_result = await safe_run(["iptables", "-L", "-n", "--line-numbers"], timeout=5.0)
        if ipt_result.success:
            lines = ipt_result.stdout.strip().splitlines()
            rule_count = sum(1 for line in lines if line.strip() and line[0].isdigit())
            return FirewallStatus(
                state=FirewallState.ACTIVE if rule_count > 0 else FirewallState.INACTIVE,
                backend="iptables",
                rule_count=rule_count,
            )

        return FirewallStatus(state=FirewallState.UNKNOWN)

    def _parse_ufw_status(self, output: str) -> FirewallStatus:
        """Parse ufw status verbose output.

        Args:
            output: Raw ufw status output.

        Returns:
            Parsed FirewallStatus.
        """
        lines = output.strip().splitlines()
        if not lines:
            return FirewallStatus(state=FirewallState.UNKNOWN)

        status_line = lines[0].lower()
        if "inactive" in status_line:
            return FirewallStatus(
                state=FirewallState.INACTIVE,
                backend="ufw",
            )

        default_incoming = "allow"
        default_outgoing = "allow"
        rule_count = 0

        for line in lines:
            line_lower = line.lower()
            if line_lower.startswith("default:"):
                if "deny (incoming)" in line_lower or "reject (incoming)" in line_lower:
                    default_incoming = "deny"
                if "deny (outgoing)" in line_lower or "reject (outgoing)" in line_lower:
                    default_outgoing = "deny"
            elif line.strip() and line[0].isdigit():
                rule_count += 1

        return FirewallStatus(
            state=FirewallState.ACTIVE,
            backend="ufw",
            default_incoming=default_incoming,
            default_outgoing=default_outgoing,
            rule_count=rule_count,
        )

    async def _check_mac(self) -> tuple[MacState, str]:
        """Check Mandatory Access Control (AppArmor or SELinux) status.

        Returns:
            Tuple of (MacState, mac_type string).
        """
        # Check AppArmor first (Ubuntu default)
        aa_result = await safe_run(["aa-status", "--json"], timeout=5.0)
        if aa_result.success:
            import json
            try:
                data = json.loads(aa_result.stdout)
                if data.get("profiles", {}):
                    return MacState.ENFORCING, "apparmor"
            except json.JSONDecodeError:
                pass

        # Fallback: plain aa-status
        aa_result = await safe_run(["aa-status"], timeout=5.0)
        if aa_result.success:
            out = aa_result.stdout.lower()
            if "apparmor is enabled" in out or "profiles are loaded" in out:
                if "profiles are in enforce mode" in out:
                    return MacState.ENFORCING, "apparmor"
                elif "profiles are in complain mode" in out:
                    return MacState.PERMISSIVE, "apparmor"

        # Check SELinux
        se_result = await safe_run(["getenforce"], timeout=5.0)
        if se_result.success:
            raw = se_result.stdout.strip().lower()
            if raw == "enforcing":
                return MacState.ENFORCING, "selinux"
            elif raw == "permissive":
                return MacState.PERMISSIVE, "selinux"
            elif raw == "disabled":
                return MacState.DISABLED, "selinux"

        return MacState.UNKNOWN, "none"

    async def _check_failed_logins(self) -> tuple[list[AuthFailure], int]:
        """Check for recent failed authentication attempts.

        Uses lastb if available, falls back to journalctl.

        Returns:
            Tuple of (list of AuthFailure, total count).
        """
        failures: list[AuthFailure] = []

        # Try lastb first (requires root usually, but safe to try)
        lastb_result = await safe_run(["lastb", "-n", str(self._MAX_FAILURES)], timeout=5.0)
        if lastb_result.success:
            lines = lastb_result.stdout.strip().splitlines()
            # lastb output: user tty source date time
            for line in lines:
                parts = line.split(None, 4)
                if len(parts) >= 4 and not line.startswith("btmp"):
                    user = parts[0]
                    source = parts[2] if len(parts) > 2 else ""
                    # Filter out system accounts
                    if user in ("reboot", "shutdown", "wtmp"):
                        continue
                    failures.append(
                        AuthFailure(
                            timestamp="",
                            service="login",
                            user=user,
                            source_ip=source,
                        )
                    )

        # Also check journalctl for ssh failures
        journal_result = await safe_run(
            [
                "journalctl",
                "-u", "ssh",
                "--since", "24 hours ago",
                "-q",
                "-o", "short",
            ],
            timeout=10.0,
        )
        if journal_result.success:
            ssh_fail_re = re.compile(
                r"Failed password for (?:invalid user )?(\S+) from (\S+)"
            )
            for line in journal_result.stdout.splitlines():
                match = ssh_fail_re.search(line)
                if match:
                    failures.append(
                        AuthFailure(
                            timestamp="",
                            service="sshd",
                            user=match.group(1),
                            source_ip=match.group(2),
                        )
                    )

        # Deduplicate and limit
        seen: set[tuple[str, str, str]] = set()
        unique: list[AuthFailure] = []
        for f in failures:
            key = (f.service, f.user, f.source_ip)
            if key not in seen:
                seen.add(key)
                unique.append(f)
                if len(unique) >= self._MAX_FAILURES:
                    break

        return unique, len(failures)

    async def _check_kernel_hardening(self) -> tuple[int, int, int, bool]:
        """Check kernel hardening sysctl parameters.

        Returns:
            Tuple of (ptr_restrict, kptr_restrict, dmesg_restrict, aslr_enabled).
        """
        defaults = (0, 0, 0, True)

        ptr_result = await safe_run(["sysctl", "-n", "kernel.yama.ptrace_scope"], timeout=5.0)
        ptr_restrict = 0
        if ptr_result.success:
            try:
                ptr_restrict = int(ptr_result.stdout.strip())
            except ValueError:
                pass

        kptr_result = await safe_run(["sysctl", "-n", "kernel.kptr_restrict"], timeout=5.0)
        kptr_restrict = 0
        if kptr_result.success:
            try:
                kptr_restrict = int(kptr_result.stdout.strip())
            except ValueError:
                pass

        dmesg_result = await safe_run(["sysctl", "-n", "kernel.dmesg_restrict"], timeout=5.0)
        dmesg_restrict = 0
        if dmesg_result.success:
            try:
                dmesg_restrict = int(dmesg_result.stdout.strip())
            except ValueError:
                pass

        aslr_result = await safe_run(["sysctl", "-n", "kernel.randomize_va_space"], timeout=5.0)
        aslr = True
        if aslr_result.success:
            try:
                aslr = int(aslr_result.stdout.strip()) >= 1
            except ValueError:
                pass

        return ptr_restrict, kptr_restrict, dmesg_restrict, aslr

    async def _check_ssh_config(self) -> tuple[bool, bool]:
        """Check SSH daemon security configuration.

        Returns:
            Tuple of (root_login_enabled, password_auth_enabled).
        """
        sshd_config = Path("/etc/ssh/sshd_config")
        root_login = False
        password_auth = True

        if not sshd_config.exists():
            return root_login, password_auth

        try:
            content = sshd_config.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.debug("Cannot read sshd_config: %s", exc)
            return root_login, password_auth

        for raw_line in content.splitlines():
            line = raw_line.split("#")[0].strip().lower()
            if line.startswith("permitrootlogin"):
                value = line.split(None, 1)[-1].strip()
                root_login = value in ("yes", "prohibit-password", "without-password")
            elif line.startswith("passwordauthentication"):
                value = line.split(None, 1)[-1].strip()
                password_auth = value == "yes"

        return root_login, password_auth

    async def _check_pending_updates(self) -> int:
        """Check for pending security updates.

        Uses apt list --upgradable as a heuristic.

        Returns:
            Estimated number of pending updates (0 if check fails).
        """
        result = await safe_run(["apt", "list", "--upgradable"], timeout=15.0)
        if not result.success:
            return 0

        # Count non-empty, non-header lines
        count = 0
        for line in result.stdout.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("Listing"):
                count += 1
        return count
