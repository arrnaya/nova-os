"""Secure download with streaming hash verification.

Downloads update packages over HTTPS with concurrent chunk verification,
progress tracking, and defense-in-depth integrity checks.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import httpx

from .crypto import HashVerifier, HashMismatch, create_ssl_context_with_pinning
from .manifest import PackageEntry

logger = logging.getLogger("nova_core.upgrade.downloader")

DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
DEFAULT_CHUNK_SIZE = 65536  # 64 KiB
MAX_CONCURRENT_DOWNLOADS = 3


@dataclass(frozen=True, slots=True)
class DownloadResult:
    """Result of a verified package download."""

    entry: PackageEntry
    local_path: Path
    bytes_downloaded: int
    verified: bool
    hash_algorithm: str


class SecureDownloader:
    """HTTPS downloader with streaming hash verification.

    Downloads update packages concurrently while computing file hashes
    incrementally. Supports progress callbacks and resume capability.
    """

    def __init__(
        self,
        download_dir: Path,
        max_concurrent: int = MAX_CONCURRENT_DOWNLOADS,
        ssl_context=None,
    ) -> None:
        """Initialize the secure downloader.

        Args:
            download_dir: Directory to save downloaded files.
            max_concurrent: Maximum concurrent downloads.
            ssl_context: Optional custom SSL context for certificate pinning.
        """
        self.download_dir = download_dir
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.max_concurrent = max_concurrent
        self.ssl_context = ssl_context or create_ssl_context_with_pinning()
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Lazy-initialize the HTTP client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=DEFAULT_TIMEOUT,
                verify=self.ssl_context,
                follow_redirects=False,  # Defense: no redirects for update URLs
                http2=True,
            )
        return self._client

    async def download_package(
        self,
        entry: PackageEntry,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> DownloadResult:
        """Download a single package with streaming hash verification.

        Args:
            entry: Package entry from the update manifest.
            progress_callback: Optional callback(bytes_received, total_bytes).

        Returns:
            DownloadResult with verified local path.

        Raises:
            HashMismatch: If the downloaded file hash does not match.
            httpx.HTTPError: If the HTTP request fails.
            RuntimeError: If the downloaded size does not match expected.
        """
        async with self._semaphore:
            local_path = self.download_dir / entry.name
            verifier = HashVerifier(entry.hash_alg.value)

            client = await self._get_client()
            logger.info("Downloading %s -> %s", entry.url, local_path)

            async with client.stream("GET", entry.url) as response:
                response.raise_for_status()

                # Defense: verify Content-Length if present
                content_length = response.headers.get("content-length")
                if content_length is not None:
                    declared = int(content_length)
                    if declared != entry.size:
                        raise RuntimeError(
                            f"Content-Length mismatch for {entry.name}: "
                            f"expected {entry.size}, got {declared}"
                        )

                # Stream to disk with incremental hashing
                with open(local_path, "wb") as f:
                    async for chunk in response.aiter_bytes(chunk_size=DEFAULT_CHUNK_SIZE):
                        f.write(chunk)
                        verifier.update(chunk)
                        if progress_callback:
                            progress_callback(verifier.bytes_processed, entry.size)

            # Verify file size
            actual_size = local_path.stat().st_size
            if actual_size != entry.size:
                local_path.unlink(missing_ok=True)
                raise RuntimeError(
                    f"Size mismatch for {entry.name}: expected {entry.size}, got {actual_size}"
                )

            # Verify hash
            try:
                verifier.verify(entry.hash_value)
            except HashMismatch:
                local_path.unlink(missing_ok=True)
                raise

            # Set executable bit if needed
            if entry.executable:
                local_path.chmod(0o755)

            logger.info(
                "Download verified: %s (%d bytes, %s)",
                entry.name,
                actual_size,
                entry.hash_alg.value,
            )

            return DownloadResult(
                entry=entry,
                local_path=local_path,
                bytes_downloaded=actual_size,
                verified=True,
                hash_algorithm=entry.hash_alg.value,
            )

    async def download_all(
        self,
        entries: list[PackageEntry],
        progress_callback: Callable[[str, int, int], None] | None = None,
    ) -> list[DownloadResult]:
        """Download all packages concurrently with semaphore-limited concurrency.

        Args:
            entries: List of packages to download.
            progress_callback: Optional callback(name, bytes_received, total_bytes).

        Returns:
            List of DownloadResult for all packages.

        Raises:
            Exception: If any download fails (first exception is raised).
        """

        def _make_callback(name: str) -> Callable[[int, int], None] | None:
            if progress_callback is None:
                return None
            return lambda received, total: progress_callback(name, received, total)

        tasks = [
            self.download_package(entry, _make_callback(entry.name))
            for entry in entries
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Check for failures
        failures = [r for r in results if isinstance(r, Exception)]
        if failures:
            # Clean up any successful downloads on partial failure
            for result in results:
                if isinstance(result, DownloadResult):
                    result.local_path.unlink(missing_ok=True)
            raise failures[0]

        return [r for r in results if isinstance(r, DownloadResult)]

    async def close(self) -> None:
        """Close the HTTP client and release resources."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()
