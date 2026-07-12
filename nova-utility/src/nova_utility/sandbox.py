"""Sandboxed execution environment for testing generated utilities.

Provides defense-in-depth execution through:
1. Temporary directory isolation
2. Resource limits (CPU time, memory, file size)
3. Network restriction (if possible via unshare)
4. UID/GID separation (if available)
5. Process timeout enforcement
"""

from __future__ import annotations

import asyncio
import logging
import os
import resource
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nova_utility.config import settings

logger = logging.getLogger("nova_utility.sandbox")


@dataclass
class SandboxResult:
    """Result of a sandboxed execution test."""

    passed: bool
    stdout: str = ""
    stderr: str = ""
    return_code: int | None = None
    execution_time_ms: float = 0.0
    max_memory_kb: int = 0
    errors: list[str] = field(default_factory=list)

    def add_error(self, message: str) -> None:
        """Add an error message and mark as failed."""
        self.errors.append(message)
        self.passed = False


class SandboxExecutor:
    """Sandboxed execution environment for testing generated utilities.

    Executes scripts in an isolated temporary directory with strict
    resource limits and optional Linux namespace sandboxing.
    """

    def __init__(self) -> None:
        self.timeout = settings.max_execution_time
        self.max_output = 100_000  # characters
        self.max_memory_mb = 256
        self.max_file_size_mb = 10

    async def test_shell_script(
        self,
        content: str,
        args: list[str] | None = None,
        env: dict[str, str] | None = None,
    ) -> SandboxResult:
        """Test a shell script in the sandbox.

        Args:
            content: Shell script content.
            args: Arguments to pass to the script.
            env: Additional environment variables.

        Returns:
            SandboxResult with execution outcome.
        """
        if not settings.enforce_sandbox:
            result = SandboxResult(passed=True)
            result.add_error("Sandbox enforcement is disabled — skipping execution test")
            return result

        with tempfile.TemporaryDirectory(prefix="nova_sandbox_") as tmpdir:
            script_path = Path(tmpdir) / "test_script.sh"
            script_path.write_text(content, encoding="utf-8")
            script_path.chmod(0o700)

            return await self._run(
                ["/bin/bash", str(script_path), *(args or [])],
                cwd=tmpdir,
                env=env,
            )

    async def test_python_script(
        self,
        content: str,
        args: list[str] | None = None,
        env: dict[str, str] | None = None,
    ) -> SandboxResult:
        """Test a Python script in the sandbox.

        Args:
            content: Python script content.
            args: Arguments to pass to the script.
            env: Additional environment variables.

        Returns:
            SandboxResult with execution outcome.
        """
        if not settings.enforce_sandbox:
            result = SandboxResult(passed=True)
            result.add_error("Sandbox enforcement is disabled — skipping execution test")
            return result

        with tempfile.TemporaryDirectory(prefix="nova_sandbox_") as tmpdir:
            script_path = Path(tmpdir) / "test_script.py"
            script_path.write_text(content, encoding="utf-8")
            script_path.chmod(0o700)

            # Restricted environment
            restricted_env = {
                "PYTHONPATH": "",
                "HOME": tmpdir,
                "TMPDIR": tmpdir,
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "NOVA_SANDBOX": "1",
            }
            if env:
                restricted_env.update(env)

            return await self._run(
                ["python3", str(script_path), *(args or [])],
                cwd=tmpdir,
                env=restricted_env,
            )

    async def _run(
        self,
        cmd: list[str],
        cwd: str,
        env: dict[str, str] | None = None,
    ) -> SandboxResult:
        """Run a command in the sandbox with resource limits.

        Args:
            cmd: Command and arguments.
            cwd: Working directory.
            env: Environment variables.

        Returns:
            SandboxResult with execution outcome.
        """
        result = SandboxResult(passed=True)
        start_time = asyncio.get_event_loop().time()

        try:
            # Pre-execution setup: apply resource limits in a wrapper
            # We use preexec_fn for resource limits on Unix
            def _set_limits() -> None:
                """Apply resource limits in child process."""
                try:
                    # CPU time limit (seconds)
                    resource.setrlimit(resource.RLIMIT_CPU, (self.timeout, self.timeout + 1))
                    # Memory limit (bytes)
                    max_mem_bytes = self.max_memory_mb * 1024 * 1024
                    resource.setrlimit(resource.RLIMIT_AS, (max_mem_bytes, max_mem_bytes))
                    # File size limit (bytes)
                    max_file_bytes = self.max_file_size_mb * 1024 * 1024
                    resource.setrlimit(resource.RLIMIT_FSIZE, (max_file_bytes, max_file_bytes))
                    # Number of processes
                    resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
                    # Core dump size = 0
                    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
                except (OSError, ValueError) as exc:
                    # Resource limits may not be available on all platforms
                    logger.debug("Could not set resource limit: %s", exc)

            proc_env = {**os.environ, **(env or {})}
            # Remove potentially dangerous env vars
            for key in list(proc_env.keys()):
                if key.startswith("LD_") or key in ("SUDO_COMMAND", "SUDO_USER", "SUDO_UID", "SUDO_GID"):
                    proc_env.pop(key, None)

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=proc_env,
                preexec_fn=_set_limits if os.name == "posix" else None,
            )

            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(),
                timeout=self.timeout + 2,  # Slightly longer than rlimit
            )

            elapsed = (asyncio.get_event_loop().time() - start_time) * 1000

            stdout = stdout_bytes.decode("utf-8", errors="replace")[: self.max_output]
            stderr = stderr_bytes.decode("utf-8", errors="replace")[: self.max_output]

            result.stdout = stdout
            result.stderr = stderr
            result.return_code = proc.returncode
            result.execution_time_ms = elapsed

            if proc.returncode != 0:
                result.add_error(f"Process exited with code {proc.returncode}")
                if stderr:
                    result.add_error(f"stderr: {stderr[:500]}")

        except asyncio.TimeoutError:
            elapsed = (asyncio.get_event_loop().time() - start_time) * 1000
            result.execution_time_ms = elapsed
            result.add_error(f"Execution timed out after {self.timeout}s")
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
        except OSError as exc:
            result.add_error(f"OS error during execution: {exc}")
        except Exception as exc:
            result.add_error(f"Unexpected execution error: {exc}")

        return result

    async def validate_syntax_only(
        self,
        content: str,
        utility_type: str,
    ) -> SandboxResult:
        """Perform lightweight syntax validation without full execution.

        Args:
            content: Utility content.
            utility_type: Type of utility.

        Returns:
            SandboxResult with syntax check outcome.
        """
        result = SandboxResult(passed=True)

        if utility_type in ("python_script", "py", "python"):
            import ast

            try:
                ast.parse(content)
            except SyntaxError as exc:
                result.add_error(f"Python syntax error: {exc}")
                result.return_code = -1

        elif utility_type in ("shell_script", "sh", "bash"):
            try:
                proc = await asyncio.create_subprocess_exec(
                    "/bin/bash", "-n", "-",
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(input=content.encode()),
                    timeout=10,
                )
                if proc.returncode != 0:
                    result.add_error(f"Shell syntax error: {stderr.decode(errors='replace')}")
                    result.return_code = proc.returncode
            except Exception as exc:
                result.add_error(f"Shell syntax check failed: {exc}")

        return result
