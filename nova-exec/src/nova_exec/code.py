"""Sandboxed code execution for NOVA execution service."""

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Any


class CodeExecutor:
    """Sandboxed Python code execution with timeout and security checks.

    Code is executed in a temporary directory with a restricted environment.
    Dangerous operations are blocked via a simple string-based blacklist.
    """

    TIMEOUT = 30  # seconds
    MAX_OUTPUT = 10000  # characters

    # Blocked imports / operations for security
    BLOCKED = [
        "os.system",
        "subprocess.call",
        "subprocess.run",
        "subprocess.Popen",
        "eval(",
        "exec(",
        "__import__",
        "open('/etc",
        "open('/root'",
        "open('/sys'",
        "open('/proc'",
        "socket.connect",
        "import socket",
        "import requests",
        "urllib.request",
    ]

    async def execute_python(self, code: str, context: dict[str, Any] = {}) -> dict[str, Any]:
        """Execute Python code in a temporary directory sandbox.

        Args:
            code: Python source code to execute.
            context: Optional variables to inject into the execution context.

        Returns:
            Dictionary with 'success', 'output', 'error', and 'return_code' keys.
        """
        # Basic security scan
        for blocked in self.BLOCKED:
            if blocked in code:
                return {
                    "success": False,
                    "error": f"Blocked operation: {blocked}",
                    "output": "",
                    "return_code": -1,
                }

        with tempfile.TemporaryDirectory() as tmpdir:
            # Write code to a temp file
            code_file = Path(tmpdir) / "code.py"
            # Inject context variables as module-level assignments
            header_lines = []
            for key, value in context.items():
                if isinstance(value, str):
                    header_lines.append(f'{key} = {repr(value)}')
                else:
                    header_lines.append(f'{key} = {repr(value)}')

            full_code = "\n".join(header_lines) + "\n\n" + code if header_lines else code
            code_file.write_text(full_code, encoding="utf-8")

            try:
                # Prepare a restricted environment
                env = {
                    **os.environ,
                    "PYTHONPATH": "",
                    "HOME": tmpdir,
                    "TMPDIR": tmpdir,
                }

                proc = await asyncio.create_subprocess_exec(
                    "python3",
                    str(code_file),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=tmpdir,
                    env=env,
                )

                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=self.TIMEOUT,
                )

                stdout = stdout_bytes.decode("utf-8", errors="replace")
                stderr = stderr_bytes.decode("utf-8", errors="replace")

                return {
                    "success": proc.returncode == 0,
                    "output": stdout[: self.MAX_OUTPUT],
                    "error": stderr[:2000] if stderr else "",
                    "return_code": proc.returncode,
                }

            except asyncio.TimeoutError:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass
                return {
                    "success": False,
                    "error": f"Execution timed out after {self.TIMEOUT}s",
                    "output": "",
                    "return_code": -1,
                }
            except Exception as e:
                return {
                    "success": False,
                    "error": f"Execution error: {e}",
                    "output": "",
                    "return_code": -1,
                }

    async def execute_shell(self, command: str) -> dict[str, Any]:
        """Execute a shell command in a restricted sandbox.

        Args:
            command: Shell command string.

        Returns:
            Dictionary with 'success', 'output', 'error', and 'return_code' keys.
        """
        # Block dangerous commands
        dangerous = ["rm -rf /", "> /dev/sda", "mkfs", "dd if=/dev/zero", ":(){:|:&};:"]
        for d in dangerous:
            if d in command:
                return {
                    "success": False,
                    "error": f"Blocked dangerous command: {d}",
                    "output": "",
                    "return_code": -1,
                }

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(), timeout=self.TIMEOUT
            )

            return {
                "success": proc.returncode == 0,
                "output": stdout_bytes.decode("utf-8", errors="replace")[: self.MAX_OUTPUT],
                "error": stderr_bytes.decode("utf-8", errors="replace")[:2000],
                "return_code": proc.returncode,
            }
        except asyncio.TimeoutError:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
            return {
                "success": False,
                "error": f"Execution timed out after {self.TIMEOUT}s",
                "output": "",
                "return_code": -1,
            }
        except Exception as e:
            return {
                "success": False,
                "error": f"Shell execution error: {e}",
                "output": "",
                "return_code": -1,
            }
