"""Agent definitions for NOVA OS.

Each agent encapsulates a domain of execution: files, browser, applications,
email, code, and search. Agents are instantiated on demand by the TaskPlanner
and execute a single step from the generated plan.
"""

import asyncio
import logging
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict

import httpx

logger = logging.getLogger("nova_core.agents")


class BaseAgent:
    """Base class for all NOVA agents."""

    async def execute(self, step: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a single plan step and return a structured result.

        Args:
            step: Plan step dict with keys like 'agent', 'action', 'description'.

        Returns:
            Result dict with at least 'type', 'description', and 'success' keys.
        """
        raise NotImplementedError


class FileAgent(BaseAgent):
    """File system operations: find, open, read, write."""

    async def execute(self, step: Dict[str, Any]) -> Dict[str, Any]:
        action = step.get("action", "find")
        query = step.get("query", "")
        target = step.get("target", "")

        if action == "find":
            result = await self._find_files(query)
        elif action == "open":
            result = await self._open_file(target)
        elif action == "read":
            result = await self._read_file(target)
        else:
            result = {
                "type": "file",
                "description": f"Unknown file action: {action}",
                "success": False,
            }
        return result

    async def _find_files(self, query: str) -> Dict[str, Any]:
        search_terms = [w for w in query.lower().split() if len(w) > 3]
        home = Path.home()
        found = []
        for root in [home / "Documents", home / "Downloads", home / "Desktop"]:
            if root.exists():
                for f in root.rglob("*"):
                    if f.is_file() and any(term in f.name.lower() for term in search_terms):
                        found.append(str(f))
                        if len(found) >= 5:
                            break
        return {
            "type": "file_search",
            "description": f"Found {len(found)} file(s)",
            "success": True,
            "files": found,
        }

    async def _open_file(self, target: str) -> Dict[str, Any]:
        proc = await asyncio.create_subprocess_exec(
            "xdg-open", target,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return {
            "type": "file_open",
            "description": f"Opened {target}",
            "success": True,
        }

    async def _read_file(self, target: str) -> Dict[str, Any]:
        try:
            path = Path(target)
            if not path.exists():
                path = Path.home() / "Documents" / target
            if path.exists():
                content = path.read_text()[:5000]
                return {
                    "type": "file_read",
                    "description": f"Read {path.name}",
                    "success": True,
                    "content": content,
                }
            return {
                "type": "file_read",
                "description": f"File not found: {target}",
                "success": False,
            }
        except Exception as exc:
            return {
                "type": "file_read",
                "description": f"Error reading {target}: {exc}",
                "success": False,
            }


class BrowserAgent(BaseAgent):
    """Web browsing and search via httpx."""

    async def execute(self, step: Dict[str, Any]) -> Dict[str, Any]:
        action = step.get("action", "navigate")
        if action == "search":
            return await self._web_search(step.get("query", ""))
        elif action == "navigate":
            return await self._navigate(step.get("url", ""))
        return {
            "type": "browser",
            "description": f"Unknown browser action: {action}",
            "success": False,
        }

    async def _web_search(self, query: str) -> Dict[str, Any]:
        search_url = f"https://html.duckduckgo.com/html/?q={query.replace(' ', '+')}"
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                response = await client.get(search_url, headers={"User-Agent": "NOVA-OS/0.1"})
                html = response.text
                results = []
                for match in re.finditer(
                    r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
                    html,
                    re.DOTALL,
                ):
                    url = match.group(1)
                    title = re.sub(r"<[^>]+>", "", match.group(2))
                    if url and title:
                        results.append({"title": title.strip(), "url": url})
                        if len(results) >= 5:
                            break
                return {
                    "type": "web_search",
                    "description": f"Found {len(results)} search results",
                    "success": True,
                    "results": results,
                }
        except Exception as exc:
            return {
                "type": "web_search",
                "description": f"Search failed: {exc}",
                "success": False,
            }

    async def _navigate(self, url: str) -> Dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                response = await client.get(url, headers={"User-Agent": "NOVA-OS/0.1"})
                text = re.sub(r"<[^>]+>", " ", response.text)
                text = re.sub(r"\s+", " ", text).strip()[:3000]
                return {
                    "type": "web_navigate",
                    "description": f"Fetched {url}",
                    "success": True,
                    "content": text,
                }
        except Exception as exc:
            return {
                "type": "web_navigate",
                "description": f"Failed to fetch {url}: {exc}",
                "success": False,
            }


class AppControlAgent(BaseAgent):
    """Application control via xdotool and pactl."""

    async def execute(self, step: Dict[str, Any]) -> Dict[str, Any]:
        action = step.get("action", "execute")
        if action == "open":
            return await self._open_app(step.get("app", ""))
        elif action == "close":
            return await self._close_app(step.get("app", ""))
        return await self._execute_command(step.get("command", ""))

    async def _open_app(self, app: str) -> Dict[str, Any]:
        proc = await asyncio.create_subprocess_exec(
            app,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {
            "type": "app_open",
            "description": f"Opened {app}",
            "success": True,
        }

    async def _close_app(self, app: str) -> Dict[str, Any]:
        proc = await asyncio.create_subprocess_exec(
            "pkill", "-f", app,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        await proc.communicate()
        return {
            "type": "app_close",
            "description": f"Closed {app}",
            "success": True,
        }

    async def _execute_command(self, command: str) -> Dict[str, Any]:
        allowed = {"volume", "brightness", "mute", "unmute", "play", "pause", "next", "prev"}
        if not any(a in command.lower() for a in allowed):
            return {
                "type": "app_control",
                "description": f"Command not allowed: {command}",
                "success": False,
            }

        cmd_map = {
            "volume up": ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+10%"],
            "volume down": ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-10%"],
            "mute": ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"],
            "unmute": ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"],
        }
        cmd = cmd_map.get(command.lower(), command.split())
        if isinstance(cmd, str):
            cmd = cmd.split()

        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        return {
            "type": "app_control",
            "description": f"Executed: {command}",
            "success": proc.returncode == 0,
        }


class EmailAgent(BaseAgent):
    """Email drafting and sending."""

    async def execute(self, step: Dict[str, Any]) -> Dict[str, Any]:
        action = step.get("action", "draft")
        content = step.get("content", "")

        to = self._extract_email(content)
        subject = self._extract_subject(content)
        body = self._generate_body(content)

        drafts_dir = Path.home() / ".nova" / "drafts"
        drafts_dir.mkdir(parents=True, exist_ok=True)
        draft_file = drafts_dir / f"draft_{int(asyncio.get_event_loop().time())}.txt"
        draft_file.write_text(f"To: {to}\nSubject: {subject}\n\n{body}")

        return {
            "type": "email_draft",
            "description": f"Drafted email to {to}",
            "success": True,
            "draft_path": str(draft_file),
            "to": to,
            "subject": subject,
            "reversible": True,
        }

    def _extract_email(self, text: str) -> str:
        match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", text)
        return match.group(0) if match else "unknown@example.com"

    def _extract_subject(self, text: str) -> str:
        lines = text.split(".")
        for line in lines:
            if "subject" in line.lower():
                return line.split("subject", 1)[-1].strip(": ")
        return "Re: your request"

    def _generate_body(self, text: str) -> str:
        return f"Hi,\n\nRegarding your request: {text}\n\nBest regards,\nNOVA"


class CodeAgent(BaseAgent):
    """Sandboxed Python code execution."""

    TIMEOUT = 30
    MAX_OUTPUT = 5000
    BLOCKED = [
        "os.system",
        "subprocess.call",
        "eval(",
        "exec(",
        "open('/etc",
        "open('/root",
        "__import__",
        "socket.connect",
    ]

    async def execute(self, step: Dict[str, Any]) -> Dict[str, Any]:
        code = step.get("code", "")
        code_block = re.search(r"```(?:python)?\n(.*?)```", code, re.DOTALL)
        if code_block:
            code = code_block.group(1)

        for blocked in self.BLOCKED:
            if blocked in code:
                return {
                    "type": "code",
                    "description": f"Blocked: {blocked}",
                    "success": False,
                    "error": "Security violation",
                }

        with tempfile.TemporaryDirectory() as tmpdir:
            code_file = Path(tmpdir) / "script.py"
            code_file.write_text(code)
            proc = await asyncio.create_subprocess_exec(
                "python3", str(code_file),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=tmpdir,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=self.TIMEOUT
                )
                return {
                    "type": "code_execution",
                    "description": "Code executed" if proc.returncode == 0 else "Code failed",
                    "success": proc.returncode == 0,
                    "output": stdout.decode()[:self.MAX_OUTPUT],
                    "error": stderr.decode()[:2000] if stderr else "",
                }
            except asyncio.TimeoutError:
                proc.kill()
                return {
                    "type": "code_execution",
                    "description": "Timed out",
                    "success": False,
                    "error": f"Execution timed out after {self.TIMEOUT}s",
                }


class SearchAgent(BaseAgent):
    """General search agent — delegates to BrowserAgent for web search."""

    async def execute(self, step: Dict[str, Any]) -> Dict[str, Any]:
        query = step.get("query", "")
        browser = BrowserAgent()
        return await browser._web_search(query)


class UtilityAgent(BaseAgent):
    """Secure dynamic utility generation via nova-utility service.

    Delegates to the nova-utility service (port 8769) to generate, validate,
    sandbox-test, and install shell scripts, Python utilities, systemd services,
    timers, cron jobs, and desktop entries.
    """

    UTILITY_PORT = 8769
    TIMEOUT = 60.0

    async def execute(self, step: Dict[str, Any]) -> Dict[str, Any]:
        action = step.get("action", "generate")
        utility_type = step.get("utility_type", "shell")
        description = step.get("description", "")
        parameters = step.get("parameters", {})

        if action == "generate":
            return await self._generate_utility(utility_type, description, parameters)
        return {
            "type": "utility",
            "description": f"Unknown utility action: {action}",
            "success": False,
        }

    async def _generate_utility(
        self, utility_type: str, description: str, parameters: Dict[str, Any]
    ) -> Dict[str, Any]:
        payload = {
            "utility_type": utility_type,
            "description": description,
            "parameters": parameters,
        }
        try:
            async with httpx.AsyncClient(timeout=self.TIMEOUT) as client:
                response = await client.post(
                    f"http://localhost:{self.UTILITY_PORT}/generate", json=payload
                )
                response.raise_for_status()
                data = response.json()
                status = data.get("status", "")
                success = status in ("INSTALLED", "SIGNED", "TESTED")
                return {
                    "type": "utility_generation",
                    "description": data.get("message", f"Utility {status}"),
                    "success": success,
                    "utility_type": utility_type,
                    "status": status,
                    "details": data,
                }
        except httpx.HTTPStatusError as exc:
            return {
                "type": "utility_generation",
                "description": f"Utility service error: {exc.response.status_code}",
                "success": False,
                "error": exc.response.text,
            }
        except Exception as exc:
            logger.error("UtilityAgent failed: %s", exc)
            return {
                "type": "utility_generation",
                "description": f"Failed to generate utility: {exc}",
                "success": False,
            }
    """General search agent — delegates to BrowserAgent for web search."""

    async def execute(self, step: Dict[str, Any]) -> Dict[str, Any]:
        query = step.get("query", "")
        browser = BrowserAgent()
        return await browser._web_search(query)
