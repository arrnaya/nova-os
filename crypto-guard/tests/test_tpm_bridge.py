"""Tests for crypto_guard.tpm_bridge module."""

from __future__ import annotations

import pytest

from crypto_guard.exceptions import HardwareBindingError
from crypto_guard.tpm_bridge import TPMBridge


class TestTPMBridge:
    def test_probe(self) -> None:
        tpm = TPMBridge()
        # available depends on host; just ensure no crash
        assert isinstance(tpm.available, bool)

    def test_get_random_unavailable(self) -> None:
        tpm = TPMBridge()
        if not tpm.available:
            with pytest.raises(HardwareBindingError):
                tpm.get_random(32)

    def test_seal_unavailable(self) -> None:
        tpm = TPMBridge()
        if not tpm.available:
            with pytest.raises(HardwareBindingError):
                tpm.seal_key(b"secret")

    def test_unseal_stub(self) -> None:
        tpm = TPMBridge()
        if tpm.available:
            sealed = tpm.seal_key(b"my_key")
            assert tpm.unseal_key(sealed) == b"my_key"
        else:
            with pytest.raises(HardwareBindingError):
                tpm.unseal_key(b"SEALED_STUB_test")
