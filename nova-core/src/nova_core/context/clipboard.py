"""Clipboard monitor — tracks clipboard changes."""

import asyncio
import logging
from typing import Callable, Optional

logger = logging.getLogger("nova_core.clipboard")


class ClipboardMonitor:
    """Monitors clipboard content for changes.

    Polls the clipboard at a configurable interval and invokes a callback
    when the content changes. Supports both Wayland (wl-paste) and X11
    (xclip) clipboard providers.
    """

    def __init__(self, callback: Optional[Callable] = None) -> None:
        self.callback = callback
        self.latest_content = ""
        self._running = False

    async def run_loop(self, interval: float = 1.0) -> None:
        """Poll clipboard for changes.

        Args:
            interval: Polling interval in seconds.
        """
        self._running = True
        while self._running:
            try:
                content = await self._get_clipboard()
                if content and content != self.latest_content:
                    self.latest_content = content
                    if self.callback:
                        try:
                            if asyncio.iscoroutinefunction(self.callback):
                                await self.callback(content)
                            else:
                                self.callback(content)
                        except Exception as exc:
                            logger.error("Clipboard callback error: %s", exc)
            except Exception as exc:
                logger.error("Clipboard monitor error: %s", exc)

            await asyncio.sleep(interval)

    async def _get_clipboard(self) -> str:
        """Read clipboard content.

        Returns:
            Clipboard text, truncated to 2000 characters.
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
        """Stop the clipboard monitoring loop."""
        self._running = False
