"""File system watcher — tracks file activity to build user context."""

from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer


class FileActivityTracker(FileSystemEventHandler):
    """Tracks file system activity to build user context.

    Watches Documents, Downloads, Desktop, and Projects directories
    and maintains a rolling list of the 100 most recent file events.
    """

    WATCH_PATHS = [
        Path.home() / "Documents",
        Path.home() / "Downloads",
        Path.home() / "Desktop",
        Path.home() / "Projects",
    ]

    IGNORE_EXTENSIONS = {".tmp", ".lock", ".swp", "~", ".pyc", ".pyo", ".class"}

    def __init__(self, callback: Optional[Callable] = None) -> None:
        self.callback = callback
        self.recent_files: List[Dict] = []
        self.observer = Observer()

    def start(self) -> None:
        """Start watching configured directories."""
        for path in self.WATCH_PATHS:
            if path.exists():
                self.observer.schedule(self, str(path), recursive=True)
        self.observer.start()

    def stop(self) -> None:
        """Stop the file system observer."""
        self.observer.stop()
        self.observer.join()

    def on_modified(self, event) -> None:
        if not event.is_directory:
            self._track_file(event.src_path, "modified")

    def on_created(self, event) -> None:
        if not event.is_directory:
            self._track_file(event.src_path, "created")

    def on_moved(self, event) -> None:
        if not event.is_directory:
            self._track_file(event.dest_path, "moved")

    def _track_file(self, path: str, action: str) -> None:
        p = Path(path)
        if p.suffix in self.IGNORE_EXTENSIONS or any(
            part.startswith(".") for part in p.parts
        ):
            return

        entry = {
            "path": str(p),
            "name": p.name,
            "action": action,
            "timestamp": datetime.now().isoformat(),
            "extension": p.suffix,
        }

        self.recent_files.insert(0, entry)
        self.recent_files = self.recent_files[:100]

        if self.callback:
            try:
                import asyncio
                if asyncio.iscoroutinefunction(self.callback):
                    asyncio.create_task(self.callback(entry))
                else:
                    self.callback(entry)
            except Exception:
                pass
