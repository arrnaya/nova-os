"""Screen context — captures and understands screen content in real time."""

import asyncio
import base64
import logging
import time
from pathlib import Path

import httpx

from ..config import settings

logger = logging.getLogger("nova_core.context")


class ScreenContext:
    """Captures and understands screen content in real time.

    Uses grim/scrot for screenshots, xdotool for active window, and
    LLaVA via Ollama for vision-based screen description.
    """

    CAPTURE_INTERVAL = 3.0
    VISION_MODEL = "llava:34b-v1.6-q4_K_M"

    def __init__(self) -> None:
        self.latest_description = ""
        self.active_window = ""
        self.clipboard_content = ""
        self._running = False

    async def run_loop(self) -> None:
        """Background loop — capture and analyze screen continuously."""
        self._running = True
        while self._running:
            try:
                screenshot_path = await self._capture_screen()
                self.active_window = await self._get_active_window()
                self.clipboard_content = await self._get_clipboard()
                if settings.enable_vision:
                    self.latest_description = await self._describe_screen(screenshot_path)
                else:
                    self.latest_description = f"Active window: {self.active_window}"

                if not settings.store_screenshots:
                    Path(screenshot_path).unlink(missing_ok=True)
            except Exception as exc:
                logger.error("Screen context error: %s", exc)

            await asyncio.sleep(self.CAPTURE_INTERVAL)

    async def _capture_screen(self) -> str:
        """Capture screen using grim (Wayland) or scrot (X11).

        Returns:
            Path to the saved screenshot file.
        """
        path = f"/tmp/nova_screen_{int(time.time())}.png"
        try:
            proc = await asyncio.create_subprocess_exec(
                "grim", path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await proc.communicate()
            if proc.returncode != 0:
                raise FileNotFoundError("grim failed")
        except (FileNotFoundError, Exception):
            try:
                proc = await asyncio.create_subprocess_exec(
                    "scrot", path,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await proc.communicate()
            except Exception as exc:
                logger.error("Screenshot failed: %s", exc)
                Path(path).write_bytes(b"")
        return path

    async def _describe_screen(self, image_path: str) -> str:
        """Use LLaVA vision model to describe screen content.

        Args:
            image_path: Path to the screenshot file.

        Returns:
            Text description of the screen content.
        """
        try:
            with open(image_path, "rb") as f:
                image_b64 = base64.b64encode(f.read()).decode()

            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{settings.ollama_host}/api/generate",
                    json={
                        "model": self.VISION_MODEL,
                        "prompt": (
                            "Describe what is on this computer screen in 2-3 sentences. "
                            "Focus on: what application is open, what content is visible, "
                            "what the user appears to be doing. Be specific and factual."
                        ),
                        "images": [image_b64],
                        "stream": False,
                    },
                )
                data = response.json()
                return data.get("response", "")
        except Exception as exc:
            logger.error("Vision description failed: %s", exc)
            return ""

    async def _get_active_window(self) -> str:
        """Get the title of the currently focused window.

        Returns:
            Window title or empty string.
        """
        try:
            proc = await asyncio.create_subprocess_exec(
                "xdotool", "getactivewindow", "getwindowname",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await proc.communicate()
            return stdout.decode().strip()
        except Exception:
            return ""

    async def _get_clipboard(self) -> str:
        """Get current clipboard content.

        Returns:
            Clipboard text content, truncated to 2000 characters.
        """
        try:
            proc = await asyncio.create_subprocess_exec(
                "wl-paste",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await proc.communicate()
            return stdout.decode().strip()[:2000]
        except Exception:
            try:
                proc = await asyncio.create_subprocess_exec(
                    "xclip", "-o", "-selection", "clipboard",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, _ = await proc.communicate()
                return stdout.decode().strip()[:2000]
            except Exception:
                return ""

    def stop(self) -> None:
        """Stop the background capture loop."""
        self._running = False
