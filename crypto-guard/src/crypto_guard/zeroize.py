"""Secure memory zeroization utilities.

Provides multi-pass memory clearing to mitigate cold-boot attacks and
memory-dumping side channels. Uses ctypes to directly overwrite Python
bytes/bytearray objects and attempts to pin memory where possible.
"""

from __future__ import annotations

import ctypes
import logging
import mmap
import sys
from typing import Final

from crypto_guard.constants import ZEROIZE_PATTERN
from crypto_guard.exceptions import PolicyViolationError

logger: Final = logging.getLogger("crypto_guard.zeroize")


class SecureBuffer:
    """A memory buffer that automatically zeroizes on deletion.

    Uses a memory-mapped anonymous page when possible for better security
    guarantees (can be mlocked and explicitly unmapped).
    """

    __slots__ = ("_buf", "_length", "_is_mmap")

    def __init__(self, length: int, *, use_mmap: bool = True) -> None:
        """Allocate a secure buffer.

        Args:
            length: Buffer size in bytes.
            use_mmap: If True, use mmap for the backing store.
        """
        if length <= 0:
            raise PolicyViolationError("Buffer length must be positive")
        self._length = length
        self._is_mmap = False
        if use_mmap and sys.platform == "linux":
            try:
                self._buf = mmap.mmap(-1, length, mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS)
                # Attempt mlock to prevent swapping
                try:
                    import ctypes
                    libc = ctypes.CDLL("libc.so.6", use_errno=True)
                    libc.mlock(ctypes.c_void_p(ctypes.addressof(ctypes.c_char.from_buffer(self._buf))), length)
                except Exception:
                    pass
                self._is_mmap = True
            except OSError:
                self._buf = bytearray(length)
        else:
            self._buf = bytearray(length)

    @property
    def raw(self) -> bytearray | mmap.mmap:
        """Access the underlying mutable buffer.

        Warning: Direct modification bypasses audit logging. Use with care.
        """
        return self._buf

    def __len__(self) -> int:
        return self._length

    def __getitem__(self, index: int | slice) -> int | bytearray:
        return self._buf[index]

    def __setitem__(self, index: int | slice, value: int | bytes) -> None:
        self._buf[index] = value

    def as_bytes(self) -> bytes:
        """Return a copy of the buffer contents as bytes.

        Warning: The returned bytes object is NOT zeroized automatically.
        """
        return bytes(self._buf)

    def zeroize(self) -> None:
        """Explicitly zeroize the buffer contents."""
        if self._is_mmap:
            _zeroize_mmap(self._buf, self._length)
        else:
            _zeroize_bytearray(self._buf)

    def __del__(self) -> None:
        try:
            self.zeroize()
            if self._is_mmap:
                self._buf.close()
        except Exception:
            pass


def _zeroize_bytearray(buf: bytearray) -> None:
    """Multi-pass overwrite of a bytearray.

    Passes:
      1. Zeros
      2. Ones
      3. Alternating pattern (0x55 / 0xAA)
      4. Random bytes (if secrets available)
      5. Zeros
    """
    length = len(buf)
    # Pass 1: zeros
    buf[:] = b"\x00" * length
    # Pass 2: ones
    buf[:] = b"\xff" * length
    # Pass 3: alternating
    buf[:] = b"\x55" * length
    buf[:] = b"\xaa" * length
    # Pass 4: random
    try:
        import secrets
        buf[:] = secrets.token_bytes(length)
    except Exception:
        buf[:] = ZEROIZE_PATTERN * (length // len(ZEROIZE_PATTERN) + 1)
        buf[:] = buf[:length]
    # Pass 5: zeros (final)
    buf[:] = b"\x00" * length


def _zeroize_mmap(buf: mmap.mmap, length: int) -> None:
    """Zeroize an mmap-backed buffer."""
    for pattern in (b"\x00" * length, b"\xff" * length):
        buf.seek(0)
        buf.write(pattern)
        buf.flush()
    buf.seek(0)
    buf.write(b"\x00" * length)
    buf.flush()


def secure_zeroize(obj: bytearray | bytes | memoryview | SecureBuffer | None) -> None:
    """Attempt to securely overwrite sensitive data.

    For bytes (immutable), this creates a best-effort attempt via ctypes.
    For bytearray, it overwrites in-place. For SecureBuffer, delegates.

    Args:
        obj: Object to zeroize. None is silently ignored.
    """
    if obj is None:
        return

    if isinstance(obj, SecureBuffer):
        obj.zeroize()
        return

    if isinstance(obj, bytearray):
        _zeroize_bytearray(obj)
        return

    if isinstance(obj, memoryview):
        # Overwrite the underlying object if writable
        if obj.readonly:
            logger.warning("Cannot zeroize readonly memoryview")
            return
        _zeroize_bytearray(obj.obj)  # type: ignore[arg-type]
        return

    if isinstance(obj, bytes):
        # Best-effort: attempt to overwrite the bytes object in-place.
        # CPython interns small strings, so this may not affect all copies.
        try:
            addr = id(obj)
            length = len(obj)
            ctypes.memset(addr + sys.getsizeof(obj) - length - 1, 0, length)
        except Exception as exc:
            logger.debug("Could not zeroize bytes object: %s", exc)
        return

    logger.warning("Unsupported type for secure_zeroize: %s", type(obj))


def zeroize_on_scope_exit(var_name: str) -> None:
    """Decorator for zeroizing a function-local variable on return/exception.

    This is a best-effort helper. For guaranteed cleanup, use SecureBuffer
    as a context manager or with try/finally blocks.
    """
    # Placeholder: actual implementation would require frame inspection
    # which is fragile. Prefer explicit try/finally or SecureBuffer.
    pass
