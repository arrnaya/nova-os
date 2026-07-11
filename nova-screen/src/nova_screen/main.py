"""Main daemon for NOVA Screen Perception Service.

Periodically captures the screen, analyzes it via LLaVA vision model,
and POSTs the resulting context to the NOVA Intelligence Core.
"""

import asyncio
import time
import traceback
from pathlib import Path
from typing import Any, Optional

import httpx

from .capture import ScreenCapture
from .vision import VisionAnalyzer, MockVisionAnalyzer

# Try to import settings from nova-core; fall back to defaults if unavailable
try:
    from nova_core.config import settings  # type: ignore
except ImportError:
    class _FallbackSettings:  # noqa: D101
        """Fallback settings when nova-core is not installed."""

        core_port: int = 8765
        ollama_host: str = "http://localhost:11434"
        debug: bool = False

    settings = _FallbackSettings()  # type: ignore


class ScreenDaemon:
    """Background daemon that captures and analyzes screen context.

    Runs an infinite loop that:
    1. Captures the screen
    2. Gets active window and clipboard
    3. Analyzes the screenshot via LLaVA
    4. POSTs the context to nova-core

    Attributes:
        capture_interval: Seconds between captures (default 3.0).
        enable_vision: Whether to run LLaVA analysis (default True).
        store_screenshots: Whether to keep screenshots on disk (default False).
    """

    DEFAULT_INTERVAL = 3.0
    DEFAULT_CORE_URL = "http://localhost:8765"
    DEFAULT_CONTEXT_ENDPOINT = "/context"

    def __init__(
        self,
        capture_interval: Optional[float] = None,
        enable_vision: bool = True,
        store_screenshots: bool = False,
        core_url: Optional[str] = None,
        ollama_host: Optional[str] = None,
        use_mock: bool = False,
    ) -> None:
        """Initialize the screen daemon.

        Args:
            capture_interval: Seconds between screen captures.
            enable_vision: Whether to analyze screenshots with LLaVA.
            store_screenshots: Whether to persist screenshots on disk.
            core_url: URL of the nova-core service.
            ollama_host: URL of the Ollama server.
            use_mock: Use mock vision analyzer instead of real LLaVA.
        """
        self.capture_interval = capture_interval or getattr(
            settings, "screen_capture_interval", self.DEFAULT_INTERVAL
        )
        self.enable_vision = enable_vision
        self.store_screenshots = store_screenshots
        self.core_url = core_url or self.DEFAULT_CORE_URL
        self.context_endpoint = f"{self.core_url}{self.DEFAULT_CONTEXT_ENDPOINT}"

        self._running = False
        self._capture = ScreenCapture()
        if use_mock:
            self._vision = MockVisionAnalyzer()
        else:
            self._vision = VisionAnalyzer(ollama_host=ollama_host)

        self._last_description = ""
        self._last_active_window = ""
        self._last_clipboard = ""
        self._capture_count = 0
        self._error_count = 0

    async def run(self) -> None:
        """Start the main capture and analysis loop.

        Runs until `stop()` is called. Handles errors gracefully,
        continuing the loop even if individual captures or analyses fail.
        """
        self._running = True
        print(f"[NOVA Screen] Daemon started — interval={self.capture_interval}s")
        print(f"[NOVA Screen] POSTing context to {self.context_endpoint}")
        print(f"[NOVA Screen] Vision enabled: {self.enable_vision}")

        # Run initial health check
        health = await self._vision.health_check()
        print(f"[NOVA Screen] Vision health: {health['status']}")

        while self._running:
            start_time = time.monotonic()
            try:
                await self._tick()
                self._capture_count += 1
            except Exception as e:
                self._error_count += 1
                if settings.debug if hasattr(settings, "debug") else False:
                    traceback.print_exc()
                else:
                    print(f"[NOVA Screen] Error in tick: {e}")

            # Sleep for the remainder of the interval
            elapsed = time.monotonic() - start_time
            sleep_time = max(0.0, self.capture_interval - elapsed)
            if sleep_time > 0 and self._running:
                await asyncio.sleep(sleep_time)

        print("[NOVA Screen] Daemon stopped.")

    async def _tick(self) -> None:
        """Execute a single capture-analyze-report cycle.

        1. Capture screenshot
        2. Gather active window and clipboard
        3. Analyze with LLaVA (if enabled)
        4. POST context to nova-core
        5. Cleanup temporary files
        """
        # 1. Capture screen
        screenshot_path = await self._capture.capture()

        # 2. Gather metadata concurrently
        active_window, clipboard = await asyncio.gather(
            self._capture.get_active_window(),
            self._capture.get_clipboard(),
        )
        self._last_active_window = active_window
        self._last_clipboard = clipboard

        # 3. Vision analysis
        if self.enable_vision:
            description = await self._vision.describe(screenshot_path)
            self._last_description = description
        else:
            self._last_description = "Vision analysis disabled."

        # 4. Build and send context payload
        context = self._build_context(
            screenshot_path=screenshot_path,
            active_window=active_window,
            clipboard=clipboard,
            description=self._last_description,
        )
        await self._post_context(context)

        # 5. Cleanup if not storing screenshots
        if not self.store_screenshots:
            screenshot_path.unlink(missing_ok=True)
        else:
            # Still cleanup old files to prevent disk bloat
            self._capture.cleanup(max_age=300)

    def _build_context(
        self,
        screenshot_path: Path,
        active_window: str,
        clipboard: str,
        description: str,
    ) -> dict[str, Any]:
        """Build the context payload for nova-core.

        Args:
            screenshot_path: Path to the captured screenshot.
            active_window: Title of the active window.
            clipboard: Current clipboard content.
            description: LLaVA description of the screen.

        Returns:
            Dictionary with all context fields.
        """
        return {
            "source": "nova-screen",
            "timestamp": time.time(),
            "screen": {
                "description": description,
                "active_window": active_window,
                "screenshot_path": str(screenshot_path),
                "dimensions": self._capture.get_image_dimensions(screenshot_path),
            },
            "clipboard": {
                "content": clipboard,
                "has_content": bool(clipboard),
            },
            "meta": {
                "capture_count": self._capture_count,
                "error_count": self._error_count,
            },
        }

    async def _post_context(self, context: dict[str, Any]) -> None:
        """POST context data to the nova-core context endpoint.

        Args:
            context: The context dictionary to send.

        Raises:
            httpx.HTTPError: If the POST request fails after retries.
        """
        async with httpx.AsyncClient(timeout=5.0) as client:
            try:
                response = await client.post(
                    self.context_endpoint,
                    json=context,
                )
                response.raise_for_status()
                if settings.debug if hasattr(settings, "debug") else False:
                    print(f"[NOVA Screen] Context POSTed: {response.status_code}")
            except httpx.ConnectError:
                print(
                    f"[NOVA Screen] Cannot connect to nova-core at {self.core_url}. "
                    "Is the core service running?"
                )
            except httpx.HTTPStatusError as e:
                print(
                    f"[NOVA Screen] nova-core returned error {e.response.status_code}: "
                    f"{e.response.text}"
                )

    def stop(self) -> None:
        """Signal the daemon to stop on the next loop iteration."""
        self._running = False
        print("[NOVA Screen] Stop signal received.")

    @property
    def stats(self) -> dict[str, Any]:
        """Return runtime statistics."""
        return {
            "capture_count": self._capture_count,
            "error_count": self._error_count,
            "running": self._running,
            "last_description": self._last_description,
            "last_active_window": self._last_active_window,
        }


async def main() -> None:
    """Entry point for the screen daemon."""
    daemon = ScreenDaemon()

    # Handle graceful shutdown
    loop = asyncio.get_running_loop()

    def _signal_handler() -> None:
        print("\n[NOVA Screen] Shutdown signal received.")
        daemon.stop()

    try:
        for sig in ("SIGINT", "SIGTERM"):
            try:
                loop.add_signal_handler(
                    getattr(__import__("signal"), sig), _signal_handler
                )
            except (NotImplementedError, ValueError):
                pass  # Windows or already added
    except Exception:
        pass

    await daemon.run()


if __name__ == "__main__":
    asyncio.run(main())
