"""Tests for nova_core.upgrade.downloader module."""

from __future__ import annotations

from pathlib import Path

import pytest

from nova_core.upgrade.downloader import SecureDownloader, DownloadResult
from nova_core.upgrade.manifest import PackageEntry, HashAlgorithm


class TestSecureDownloader:
    """Tests for SecureDownloader class."""

    @pytest.fixture
    def download_dir(self, tmp_path: Path) -> Path:
        return tmp_path / "downloads"

    def test_init_creates_directory(self, download_dir: Path) -> None:
        assert not download_dir.exists()
        _ = SecureDownloader(download_dir)
        assert download_dir.exists()

    @pytest.mark.asyncio
    async def test_download_mocked(self, tmp_path: Path, monkeypatch) -> None:
        """Test download with mocked HTTP response."""
        download_dir = tmp_path / "downloads"
        content = b"fake package content for testing"
        expected_hash = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        # Actually hash the real content
        import hashlib
        expected_hash = hashlib.sha256(content).hexdigest()

        entry = PackageEntry(
            name="test.tar.gz",
            url="https://example.com/test.tar.gz",
            size=len(content),
            hash_alg=HashAlgorithm.SHA256,
            hash_value=expected_hash,
            install_path=".",
        )

        downloader = SecureDownloader(download_dir)

        # Mock httpx stream
        class FakeResponse:
            status_code = 200
            headers = {"content-length": str(len(content))}
            async def aiter_bytes(self, chunk_size=65536):
                yield content
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                pass
            def raise_for_status(self):
                pass

        class FakeClient:
            def stream(self, method, url):
                return FakeResponse()
            async def aclose(self):
                pass
            @property
            def is_closed(self):
                return False

        downloader._client = FakeClient()

        result = await downloader.download_package(entry)
        assert isinstance(result, DownloadResult)
        assert result.local_path.exists()
        assert result.verified is True
        assert result.bytes_downloaded == len(content)

        await downloader.close()

    @pytest.mark.asyncio
    async def test_download_hash_mismatch_cleans_up(self, tmp_path: Path) -> None:
        """Test that failed downloads are cleaned up."""
        download_dir = tmp_path / "downloads"
        content = b"fake package content"

        entry = PackageEntry(
            name="bad.tar.gz",
            url="https://example.com/bad.tar.gz",
            size=len(content),
            hash_alg=HashAlgorithm.SHA256,
            hash_value="a" * 64,  # wrong hash
            install_path=".",
        )

        class FakeResponse:
            status_code = 200
            headers = {"content-length": str(len(content))}
            async def aiter_bytes(self, chunk_size=65536):
                yield content
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                pass
            def raise_for_status(self):
                pass

        class FakeClient:
            def stream(self, method, url):
                return FakeResponse()
            async def aclose(self):
                pass
            @property
            def is_closed(self):
                return False

        downloader = SecureDownloader(download_dir)
        downloader._client = FakeClient()

        from nova_core.upgrade.crypto import HashMismatch
        with pytest.raises(HashMismatch):
            await downloader.download_package(entry)

        # File should be cleaned up
        assert not (download_dir / "bad.tar.gz").exists()
        await downloader.close()
