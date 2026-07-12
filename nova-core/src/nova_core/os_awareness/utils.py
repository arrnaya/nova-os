"""Safe subprocess execution utilities for OS awareness modules.

Provides defense-in-depth wrappers around subprocess calls with strict
input validation, command whitelisting, and comprehensive error handling.
No shell execution is ever permitted.
"""

from __future__ import annotations

import asyncio
import logging
import shlex
from dataclasses import dataclass
from typing import Final

logger = logging.getLogger("nova_core.os_awareness")

# Maximum output size to prevent memory exhaustion (1 MiB)
_MAX_OUTPUT_BYTES: Final[int] = 1_048_576

# Timeout for all subprocess calls (seconds)
_SUBPROCESS_TIMEOUT: Final[float] = 10.0

# Whitelist of allowed executable basenames for OS awareness commands.
# Any command not in this list will be rejected.
_ALLOWED_COMMANDS: Final[frozenset[str]] = frozenset({
    # System info
    "cat", "hostname", "uname", "uptime", "lsb_release", "df", "free",
    "ps", "top", "htop",
    # Network
    "ip", "ss", "netstat", "nmcli", "iw",
    # Process / service management
    "systemctl", "service", "pidof", "pgrep",
    # Hardware / sensors
    "sensors", "nvidia-smi", "lscpu", "lsmem", "lspci", "lsusb",
    # Security
    "ufw", "iptables", "aa-status", "getenforce", "sestatus",
    "lastb", "last", "who", "w",
    # Disk
    "lsblk", "fdisk", "findmnt",
    # Misc
    "sysctl", "lsmod", "modinfo",
})


@dataclass(frozen=True, slots=True)
class SafeCommandResult:
    """Result of a safely executed command.

    Attributes:
        stdout: Standard output decoded as UTF-8 (truncated if too large).
        stderr: Standard error decoded as UTF-8 (truncated if too large).
        returncode: Process exit code. Negative values indicate signal termination.
        success: True if returncode == 0 and no exception occurred.
        error: Human-readable error message if execution failed.
    """

    stdout: str = ""
    stderr: str = ""
    returncode: int = -1
    success: bool = False
    error: str = ""


def _validate_command_args(args: list[str]) -> None:
    """Validate that a command and its arguments are safe to execute.

    Performs the following checks:
    1. Command list is non-empty.
    2. Command basename is in the allowed whitelist.
    3. No shell metacharacters or injection patterns in arguments.
    4. Arguments are not excessively long.

    Args:
        args: Command and arguments as a list of strings.

    Raises:
        ValueError: If the command fails any safety check.
    """
    if not args or not args[0]:
        raise ValueError("Command list must be non-empty")

    cmd_basename = args[0].strip().split("/")[-1]
    if cmd_basename not in _ALLOWED_COMMANDS:
        raise ValueError(
            f"Command '{cmd_basename}' is not in the allowed command whitelist"
        )

    for idx, arg in enumerate(args):
        if not isinstance(arg, str):
            raise ValueError(f"Argument at index {idx} is not a string: {type(arg)}")
        if len(arg) > 4096:
            raise ValueError(f"Argument at index {idx} exceeds maximum length of 4096")
        # Reject any argument that looks like shell injection
        dangerous = {";", "|", "&", "$", "`", "<", ">", "\\", "\n", "\r"}
        if any(ch in arg for ch in dangerous):
            raise ValueError(
                f"Argument at index {idx} contains potentially dangerous characters"
            )


async def safe_run(
    args: list[str],
    *,
    timeout: float | None = None,
    max_output: int | None = None,
) -> SafeCommandResult:
    """Execute a command safely via asyncio subprocess.

    This is the ONLY subprocess interface that OS awareness modules should use.
    It enforces command whitelisting, argument sanitization, output limits,
    and timeouts to prevent resource exhaustion or command injection.

    Args:
        args: Command and arguments as a list of strings.
        timeout: Optional override for the default subprocess timeout.
        max_output: Optional override for the default max output size.

    Returns:
        SafeCommandResult with stdout, stderr, returncode, and success status.
    """
    timeout = timeout if timeout is not None else _SUBPROCESS_TIMEOUT
    max_output = max_output if max_output is not None else _MAX_OUTPUT_BYTES

    try:
        _validate_command_args(args)
    except ValueError as exc:
        logger.warning("Command validation failed: %s", exc)
        return SafeCommandResult(error=str(exc))

    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        logger.error("Failed to spawn process %s: %s", args[0], exc)
        return SafeCommandResult(error=f"Failed to spawn process: {exc}")

    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(), timeout=timeout
        )
    except asyncio.TimeoutError:
        logger.warning("Command %s timed out after %.1fs", args[0], timeout)
        try:
            proc.kill()
            await proc.wait()
        except Exception:
            pass
        return SafeCommandResult(
            error=f"Command timed out after {timeout}s", returncode=-9
        )
    except Exception as exc:
        logger.error("Unexpected error running %s: %s", args[0], exc)
        return SafeCommandResult(error=f"Unexpected error: {exc}")

    # Truncate output to prevent memory exhaustion
    stdout = stdout_bytes[:max_output].decode("utf-8", errors="replace")
    stderr = stderr_bytes[:max_output].decode("utf-8", errors="replace")

    success = proc.returncode == 0
    if not success:
        logger.debug(
            "Command %s exited with code %d: stderr=%s",
            args[0],
            proc.returncode,
            stderr[:200],
        )

    return SafeCommandResult(
        stdout=stdout,
        stderr=stderr,
        returncode=proc.returncode,
        success=success,
    )


def safe_run_sync(
    args: list[str],
    *,
    timeout: float | None = None,
    max_output: int | None = None,
) -> SafeCommandResult:
    """Synchronous wrapper around safe_run for non-async contexts.

    Args:
        args: Command and arguments as a list of strings.
        timeout: Optional override for the default subprocess timeout.
        max_output: Optional override for the default max output size.

    Returns:
        SafeCommandResult with stdout, stderr, returncode, and success status.
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop is not None:
        # We're in an async context — schedule the coroutine
        return asyncio.run_coroutine_threadsafe(
            safe_run(args, timeout=timeout, max_output=max_output), loop
        ).result()

    return asyncio.run(safe_run(args, timeout=timeout, max_output=max_output))
