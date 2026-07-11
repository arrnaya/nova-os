"""Screen capture module for NOVA OS.

Handles capturing the screen using Wayland (grim) or X11 (scrot) tools,
plus extracting active window information and clipboard content.
"""

import asyncio
import subprocess
import time
from pathlib import Path
from typing import Optional

from PIL import Image


class ScreenCapture:
    """Captures screen content and metadata from the display server.

    Supports Wayland via `grim` and X11 via `scrot`, with automatic
    fallback detection. Also retrieves active window title and clipboard
    content via platform-specific tools.
    """

    def __init__(self, output_dir: str = "/tmp/nova_screen") -> None:
        """Initialize the screen capture module.

        Args:
            output_dir: Directory to store temporary screenshots.
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._last_capture_path: Optional[Path] = None

    async def capture(self) -> Path:
        """Capture the full screen and save to a temporary file.

        Tries Wayland's `grim` first, then falls back to X11's `scrot`.

        Returns:
            Path to the saved PNG screenshot.

        Raises:
            RuntimeError: If neither capture tool is available.
        """
        timestamp = int(time.time())
        path = self.output_dir / f"nova_screen_{timestamp}.png"

        # Try Wayland first (grim), then fall back to X11 (scrot)
        try:
            proc = await asyncio.create_subprocess_exec(
                "grim",
                str(path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode == 0 and path.exists() and path.stat().st_size > 0:
                self._last_capture_path = path
                return path
        except FileNotFoundError:
            pass

        # Fallback to scrot for X11
        try:
            proc = await asyncio.create_subprocess_exec(
                "scrot",
                str(path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode == 0 and path.exists() and path.stat().st_size > 0:
                self._last_capture_path = path
                return path
        except FileNotFoundError:
            pass

        raise RuntimeError(
            "No screen capture tool available. Install 'grim' (Wayland) or 'scrot' (X11)."
        )

    async def capture_region(
        self, x: int, y: int, width: int, height: int
    ) -> Path:
        """Capture a specific region of the screen.

        Args:
            x: Horizontal offset from the top-left corner.
            y: Vertical offset from the top-left corner.
            width: Width of the region in pixels.
            height: Height of the region in pixels.

        Returns:
            Path to the saved PNG screenshot.

        Raises:
            RuntimeError: If the capture tool fails.
        """
        timestamp = int(time.time())
        path = self.output_dir / f"nova_region_{timestamp}.png"

        try:
            proc = await asyncio.create_subprocess_exec(
                "grim",
                "-g",
                f"{x},{y} {width}x{height}",
                str(path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode == 0 and path.exists():
                return path
        except FileNotFoundError:
            pass

        try:
            proc = await asyncio.create_subprocess_exec(
                "scrot",
                "-a",
                f"{x},{y},{width},{height}",
                str(path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode == 0 and path.exists():
                return path
        except FileNotFoundError:
            pass

        raise RuntimeError(
            "No screen capture tool available for region capture."
        )

    async def get_active_window(self) -> str:
        """Get the title of the currently focused window.

        Returns:
            Window title string, or empty string if unavailable.
        """
        try:
            proc = await asyncio.create_subprocess_exec(
                "xdotool",
                "getactivewindow",
                "getwindowname",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode == 0:
                return stdout.decode().strip()
        except (FileNotFoundError, subprocess.SubprocessError):
            pass

        # Fallback: try swaymsg for Wayland (Sway/Hyprland)
        try:
            proc = await asyncio.create_subprocess_exec(
                "swaymsg",
                "-t",
                "get_tree",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode == 0:
                import json
                tree = json.loads(stdout.decode())
                focused = _find_focused(tree)
                if focused:
                    return focused.get("name", "")
        except (FileNotFoundError, json.JSONDecodeError, subprocess.SubprocessError):
            pass

        return ""

    async def get_clipboard(self) -> str:
        """Get current clipboard content.

        Tries Wayland (`wl-paste`) first, then X11 (`xclip`).

        Returns:
            Clipboard content string, limited to 2000 characters.
            Returns empty string if clipboard is unavailable.
        """
        try:
            proc = await asyncio.create_subprocess_exec(
                "wl-paste",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode == 0:
                return stdout.decode().strip()[:2000]
        except (FileNotFoundError, subprocess.SubprocessError, UnicodeDecodeError):
            pass

        try:
            proc = await asyncio.create_subprocess_exec(
                "xclip",
                "-o",
                "-selection",
                "clipboard",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode == 0:
                return stdout.decode().strip()[:2000]
        except (FileNotFoundError, subprocess.SubprocessError, UnicodeDecodeError):
            pass

        return ""

    def get_image_dimensions(self, image_path: Path) -> tuple[int, int]:
        """Get the width and height of an image file.

        Args:
            image_path: Path to the image.

        Returns:
            Tuple of (width, height) in pixels.
        """
        with Image.open(image_path) as img:
            return img.size

    def cleanup(self, max_age: int = 300) -> None:
        """Remove old screenshot files from the output directory.

        Args:
            max_age: Maximum age in seconds before a file is deleted.
        """
        now = time.time()
        for f in self.output_dir.glob("*.png"):
            if f.is_file() and (now - f.stat().st_mtime) > max_age:
                f.unlink(missing_ok=True)

    @property
    def last_capture_path(self) -> Optional[Path]:
        """Path to the most recent screenshot, or None if no capture yet."""
        return self._last_capture_path


def _find_focused(node: dict) -> Optional[dict]:
    """Recursively find the focused window in a sway/hyprland tree.

    Args:
        node: A node from the swaymsg tree output.

    Returns:
        The focused node dict, or None.
    """
    if node.get("focused"):
        return node

    for child in node.get("nodes", []):
        result = _find_focused(child)
        if result:
            return result

    for child in node.get("floating_nodes", []):
        result = _find_focused(child)
        if result:
            return result

    return None
