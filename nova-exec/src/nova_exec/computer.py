"""Computer controller using xdotool and AT-SPI accessibility APIs."""

import asyncio
import subprocess
from typing import Optional


class ComputerController:
    """Controls the computer using xdotool and AT-SPI accessibility.

    All methods are async and return booleans indicating success.
    Requires xdotool and at-spi2-core to be installed on the host system.
    """

    def __init__(self) -> None:
        """Initialize the computer controller."""
        self._xdotool_available: Optional[bool] = None

    async def _check_xdotool(self) -> bool:
        """Check if xdotool is available on the system."""
        if self._xdotool_available is not None:
            return self._xdotool_available

        try:
            proc = await asyncio.create_subprocess_exec(
                "xdotool", "--version",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await proc.communicate()
            self._xdotool_available = proc.returncode == 0
        except FileNotFoundError:
            self._xdotool_available = False

        return self._xdotool_available

    async def _run(
        self,
        cmd: list[str],
        detach: bool = False,
        timeout: Optional[float] = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run a subprocess command asynchronously.

        Args:
            cmd: Command and arguments as a list.
            detach: If True, spawn the process in a new session and return immediately.
            timeout: Optional timeout in seconds.

        Returns:
            CompletedProcess with stdout, stderr, and return code.
        """
        if detach:
            subprocess.Popen(cmd, start_new_session=True)
            return subprocess.CompletedProcess(cmd, 0)

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(), timeout=timeout
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return subprocess.CompletedProcess(
                cmd, -1, "", "Command timed out"
            )

        return subprocess.CompletedProcess(
            cmd,
            proc.returncode,
            stdout_bytes.decode("utf-8", errors="replace"),
            stderr_bytes.decode("utf-8", errors="replace"),
        )

    async def click(self, x: int, y: int, button: int = 1) -> bool:
        """Click at screen coordinates.

        Args:
            x: X coordinate on screen.
            y: Y coordinate on screen.
            button: Mouse button number (1=left, 2=middle, 3=right).

        Returns:
            True if the command succeeded.
        """
        if not await self._check_xdotool():
            return False

        result = await self._run(
            ["xdotool", "mousemove", str(x), str(y), "click", str(button)]
        )
        return result.returncode == 0

    async def type_text(self, text: str, delay: int = 12) -> bool:
        """Type text with realistic keystroke delay.

        Args:
            text: The text to type.
            delay: Delay between keystrokes in milliseconds.

        Returns:
            True if the command succeeded.
        """
        if not await self._check_xdotool():
            return False

        result = await self._run(
            [
                "xdotool",
                "type",
                f"--delay={delay}",
                "--clearmodifiers",
                text,
            ]
        )
        return result.returncode == 0

    async def key_combo(self, combo: str) -> bool:
        """Press a key combination (e.g. 'ctrl+c', 'alt+Tab').

        Args:
            combo: Key combination string in xdotool format.

        Returns:
            True if the command succeeded.
        """
        if not await self._check_xdotool():
            return False

        result = await self._run(["xdotool", "key", combo])
        return result.returncode == 0

    async def focus_window(self, window_name: str) -> bool:
        """Focus a window by name.

        Args:
            window_name: Substring or title of the window to focus.

        Returns:
            True if the command succeeded.
        """
        if not await self._check_xdotool():
            return False

        result = await self._run(
            [
                "xdotool",
                "search",
                "--name",
                window_name,
                "windowfocus",
                "--sync",
            ]
        )
        return result.returncode == 0

    async def open_application(self, app_name: str) -> bool:
        """Open an application by its executable name.

        Args:
            app_name: The executable name or desktop file name.

        Returns:
            True if the launch command was issued.
        """
        await self._run([app_name], detach=True)
        return True

    async def take_screenshot_region(
        self, x: int, y: int, w: int, h: int, output: str
    ) -> bool:
        """Capture a specific region of the screen.

        Args:
            x: Region X coordinate.
            y: Region Y coordinate.
            w: Region width.
            h: Region height.
            output: Output file path for the screenshot.

        Returns:
            True if the screenshot was saved successfully.
        """
        result = await self._run(
            ["grim", "-g", f"{x},{y} {w}x{h}", output]
        )
        if result.returncode == 0:
            return True

        # Fallback to scrot for X11
        result = await self._run(
            ["scrot", "-a", f"{x},{y},{w},{h}", output]
        )
        return result.returncode == 0

    async def get_mouse_position(self) -> dict[str, int]:
        """Get current mouse cursor position.

        Returns:
            Dictionary with 'x' and 'y' keys.
        """
        if not await self._check_xdotool():
            return {"x": 0, "y": 0}

        result = await self._run(["xdotool", "getmouselocation"])
        if result.returncode != 0:
            return {"x": 0, "y": 0}

        # Parse x:123 y:456 screen:0
        parts = result.stdout.strip().split()
        pos = {"x": 0, "y": 0}
        for part in parts:
            if part.startswith("x:"):
                pos["x"] = int(part.split(":")[1])
            elif part.startswith("y:"):
                pos["y"] = int(part.split(":")[1])
        return pos

    async def get_window_list(self) -> list[dict[str, str]]:
        """List all open windows.

        Returns:
            List of window dictionaries with 'id' and 'title' keys.
        """
        if not await self._check_xdotool():
            return []

        result = await self._run(
            ["xdotool", "search", "--onlyvisible", "--class", "*", "getwindowname"]
        )
        if result.returncode != 0:
            return []

        windows: list[dict[str, str]] = []
        for line in result.stdout.strip().split("\n"):
            line = line.strip()
            if line:
                windows.append({"id": str(len(windows)), "title": line})
        return windows
