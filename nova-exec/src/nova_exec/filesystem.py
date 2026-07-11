"""File system operations for NOVA execution service."""

import asyncio
import fnmatch
import os
from pathlib import Path
from typing import Any, Optional


class FileOperations:
    """Safe file system operations for the NOVA execution layer.

    All operations are restricted to the user's home directory and common
    working paths to prevent accidental system damage. Paths outside the
    allowed scope are rejected.
    """

    MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB
    MAX_RESULTS = 100

    # Allowed base paths (no escaping outside these)
    ALLOWED_BASES: tuple[Path, ...] = (
        Path.home(),
        Path("/tmp"),
        Path("/opt/nova"),
    )

    def _sanitize_path(self, path: str) -> Path:
        """Resolve and validate a file path.

        Args:
            path: Input path string (may be relative or absolute).

        Returns:
            Resolved Path object.

        Raises:
            ValueError: If the path escapes allowed directories.
            FileNotFoundError: If the path does not exist and strict checking is needed.
        """
        resolved = Path(path).expanduser().resolve()

        for base in self.ALLOWED_BASES:
            try:
                resolved.relative_to(base)
                return resolved
            except ValueError:
                continue

        raise ValueError(f"Path '{path}' is outside allowed directories")

    async def read(self, path: str, max_bytes: Optional[int] = None) -> dict[str, Any]:
        """Read a file's contents.

        Args:
            path: Path to the file.
            max_bytes: Maximum bytes to read (default: MAX_FILE_SIZE).

        Returns:
            Dictionary with 'success', 'content', 'encoding', 'size', and 'error' keys.
        """
        limit = max_bytes or self.MAX_FILE_SIZE
        try:
            resolved = self._sanitize_path(path)
            if not resolved.exists():
                return {
                    "success": False,
                    "content": "",
                    "encoding": None,
                    "size": 0,
                    "error": "File not found",
                }

            if resolved.stat().st_size > limit:
                return {
                    "success": False,
                    "content": "",
                    "encoding": None,
                    "size": resolved.stat().st_size,
                    "error": f"File exceeds size limit of {limit} bytes",
                }

            # Try UTF-8 first, fallback to latin-1 for binary-ish files
            try:
                content = resolved.read_text(encoding="utf-8")
                encoding = "utf-8"
            except UnicodeDecodeError:
                content = resolved.read_bytes().decode("latin-1")
                encoding = "latin-1"

            return {
                "success": True,
                "content": content,
                "encoding": encoding,
                "size": len(content),
                "error": None,
            }
        except ValueError as e:
            return {
                "success": False,
                "content": "",
                "encoding": None,
                "size": 0,
                "error": str(e),
            }
        except Exception as e:
            return {
                "success": False,
                "content": "",
                "encoding": None,
                "size": 0,
                "error": f"Read error: {e}",
            }

    async def write(self, path: str, content: str, append: bool = False) -> dict[str, Any]:
        """Write or append text to a file.

        Args:
            path: Path to the file.
            content: Text content to write.
            append: If True, append instead of overwrite.

        Returns:
            Dictionary with 'success', 'bytes_written', and 'error' keys.
        """
        try:
            resolved = self._sanitize_path(path)
            resolved.parent.mkdir(parents=True, exist_ok=True)

            mode = "a" if append else "w"
            with open(resolved, mode, encoding="utf-8") as f:
                f.write(content)

            return {
                "success": True,
                "bytes_written": len(content.encode("utf-8")),
                "error": None,
            }
        except ValueError as e:
            return {"success": False, "bytes_written": 0, "error": str(e)}
        except Exception as e:
            return {"success": False, "bytes_written": 0, "error": f"Write error: {e}"}

    async def list_dir(self, path: str) -> dict[str, Any]:
        """List contents of a directory.

        Args:
            path: Path to the directory.

        Returns:
            Dictionary with 'success', 'entries', and 'error' keys.
            Each entry has 'name', 'type' (file|dir|link), and 'size'.
        """
        try:
            resolved = self._sanitize_path(path)
            if not resolved.is_dir():
                return {
                    "success": False,
                    "entries": [],
                    "error": "Not a directory",
                }

            entries: list[dict[str, Any]] = []
            for item in sorted(resolved.iterdir(), key=lambda p: p.name.lower()):
                try:
                    stat = item.stat()
                    if item.is_dir():
                        entry_type = "dir"
                    elif item.is_symlink():
                        entry_type = "link"
                    else:
                        entry_type = "file"

                    entries.append({
                        "name": item.name,
                        "type": entry_type,
                        "size": stat.st_size if entry_type == "file" else 0,
                        "modified": stat.st_mtime,
                    })
                except OSError:
                    continue

            return {
                "success": True,
                "entries": entries,
                "error": None,
            }
        except ValueError as e:
            return {"success": False, "entries": [], "error": str(e)}
        except Exception as e:
            return {"success": False, "entries": [], "error": f"List error: {e}"}

    async def search(
        self, pattern: str, root: str = "~", max_depth: int = 5
    ) -> dict[str, Any]:
        """Search for files by glob pattern.

        Args:
            pattern: Glob pattern (e.g. '*.pdf', 'report*.md').
            root: Root directory to search from.
            max_depth: Maximum directory depth to recurse.

        Returns:
            Dictionary with 'success', 'matches', and 'error' keys.
        """
        try:
            resolved_root = self._sanitize_path(root)
            matches: list[str] = []

            def recurse(current: Path, depth: int) -> None:
                if depth > max_depth:
                    return
                try:
                    for item in current.iterdir():
                        if item.is_dir() and not item.is_symlink():
                            recurse(item, depth + 1)
                        elif fnmatch.fnmatch(item.name, pattern):
                            matches.append(str(item))
                except PermissionError:
                    pass

            recurse(resolved_root, 0)
            matches = matches[: self.MAX_RESULTS]

            return {
                "success": True,
                "matches": matches,
                "error": None,
            }
        except ValueError as e:
            return {"success": False, "matches": [], "error": str(e)}
        except Exception as e:
            return {"success": False, "matches": [], "error": f"Search error: {e}"}

    async def exists(self, path: str) -> dict[str, Any]:
        """Check if a path exists and what type it is.

        Args:
            path: Path to check.

        Returns:
            Dictionary with 'success', 'exists', 'type', and 'error' keys.
        """
        try:
            resolved = self._sanitize_path(path)
            if not resolved.exists():
                return {
                    "success": True,
                    "exists": False,
                    "type": None,
                    "error": None,
                }

            if resolved.is_dir():
                file_type = "dir"
            elif resolved.is_symlink():
                file_type = "link"
            else:
                file_type = "file"

            return {
                "success": True,
                "exists": True,
                "type": file_type,
                "error": None,
            }
        except ValueError as e:
            return {"success": False, "exists": False, "type": None, "error": str(e)}
        except Exception as e:
            return {"success": False, "exists": False, "type": None, "error": str(e)}

    async def delete(self, path: str) -> dict[str, Any]:
        """Delete a file or empty directory.

        Args:
            path: Path to delete.

        Returns:
            Dictionary with 'success' and 'error' keys.
        """
        try:
            resolved = self._sanitize_path(path)
            if resolved.is_dir():
                # Only delete empty directories for safety
                if any(resolved.iterdir()):
                    return {
                        "success": False,
                        "error": "Directory is not empty",
                    }
                resolved.rmdir()
            else:
                resolved.unlink()

            return {"success": True, "error": None}
        except ValueError as e:
            return {"success": False, "error": str(e)}
        except Exception as e:
            return {"success": False, "error": f"Delete error: {e}"}
