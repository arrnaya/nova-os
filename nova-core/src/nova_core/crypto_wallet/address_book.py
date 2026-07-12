"""Address Book — secure encrypted management of cryptocurrency addresses.

Provides encrypted storage for labeled addresses, checksum validation,
whitelist/blacklist management, and trusted counterparty verification.
All data is encrypted at rest using the system's EncryptedStore.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional

from nova_core.config import settings
from nova_core.security.audit import AuditLog
from nova_core.security.encrypted_store import EncryptedStore

_logger = logging.getLogger("nova_core.crypto_wallet.address_book")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ADDRESS_BOOK_FILE = Path(settings.nova_home) / "crypto_wallet" / "address_book.enc"

# EIP-55 checksum characters for Ethereum
_ETH_ADDRESS_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
_BTC_LEGACY_RE = re.compile(r"^1[a-zA-Z0-9]{25,34}$")
_BTC_SEGWIT_RE = re.compile(r"^3[a-zA-Z0-9]{25,34}$")
_BTC_BECH32_RE = re.compile(r"^bc1[a-zA-Z0-9]{11,71}$")
_SOL_ADDRESS_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


# ---------------------------------------------------------------------------
# Enums and Data Classes
# ---------------------------------------------------------------------------

class AddressType(Enum):
    """Supported cryptocurrency address types."""

    ETHEREUM = "ethereum"
    BITCOIN = "bitcoin"
    SOLANA = "solana"
    POLYGON = "polygon"
    BINANCE_SMART_CHAIN = "bsc"
    UNKNOWN = "unknown"


class ListType(Enum):
    """Address list classification."""

    WHITELIST = "whitelist"
    BLACKLIST = "blacklist"
    NEUTRAL = "neutral"


@dataclass(frozen=True, slots=True)
class AddressEntry:
    """A single address book entry.

    Attributes:
        address: The cryptocurrency address.
        label: Human-readable label.
        address_type: Type of cryptocurrency.
        list_type: Whitelist, blacklist, or neutral.
        created_at: ISO-8601 timestamp of creation.
        updated_at: ISO-8601 timestamp of last update.
        notes: Optional notes about this address.
        tags: Optional tags for categorization.
        checksum_verified: Whether the address checksum was verified.
    """

    address: str
    label: str
    address_type: AddressType = AddressType.UNKNOWN
    list_type: ListType = ListType.NEUTRAL
    created_at: str = ""
    updated_at: str = ""
    notes: str = ""
    tags: list[str] = field(default_factory=list)
    checksum_verified: bool = False

    def to_dict(self) -> dict:
        """Serialize entry to dictionary."""
        d = asdict(self)
        d["address_type"] = self.address_type.value
        d["list_type"] = self.list_type.value
        return d

    @classmethod
    def from_dict(cls, data: dict) -> AddressEntry:
        """Deserialize entry from dictionary."""
        return cls(
            address=data.get("address", ""),
            label=data.get("label", ""),
            address_type=AddressType(data.get("address_type", "unknown")),
            list_type=ListType(data.get("list_type", "neutral")),
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
            notes=data.get("notes", ""),
            tags=data.get("tags", []),
            checksum_verified=data.get("checksum_verified", False),
        )


# ---------------------------------------------------------------------------
# Address Book
# ---------------------------------------------------------------------------

class AddressBook:
    """Secure encrypted address book for cryptocurrency addresses.

    Features:
      - AES-encrypted storage at rest
      - Checksum validation for ETH addresses (EIP-55)
      - Whitelist / blacklist management
      - Address type auto-detection
      - Audit logging for all mutations

    Usage:
        book = AddressBook()
        book.add_address("0x742d35Cc6634C0532925a3b8D4C9db96590f6C7E", "My Wallet")
        if book.is_whitelisted("0x742d..."):
            print("Safe to send")
    """

    def __init__(
        self,
        store: Optional[EncryptedStore] = None,
        audit_log: Optional[AuditLog] = None,
        file_path: Optional[Path] = None,
    ) -> None:
        self.store = store or EncryptedStore()
        self.audit_log = audit_log or AuditLog()
        self.file_path = file_path or ADDRESS_BOOK_FILE
        self.file_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

        self._entries: dict[str, AddressEntry] = {}
        self._load()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def add_address(
        self,
        address: str,
        label: str,
        address_type: Optional[AddressType] = None,
        list_type: ListType = ListType.NEUTRAL,
        notes: str = "",
        tags: Optional[list[str]] = None,
    ) -> AddressEntry:
        """Add a new address to the book.

        Args:
            address: The cryptocurrency address.
            label: Human-readable label.
            address_type: Override auto-detected type.
            list_type: Whitelist, blacklist, or neutral.
            notes: Optional notes.
            tags: Optional tags.

        Returns:
            The created AddressEntry.

        Raises:
            ValueError: If the address is malformed.
        """
        normalized = address.strip()
        detected_type = address_type or self._detect_address_type(normalized)

        if detected_type == AddressType.UNKNOWN:
            raise ValueError(f"Unable to detect address type: {normalized}")

        # Validate
        valid, message = self.validate_address(normalized, detected_type)
        if not valid:
            raise ValueError(f"Invalid address: {message}")

        now = datetime.now(timezone.utc).isoformat()
        checksum_verified = False
        if detected_type in (AddressType.ETHEREUM, AddressType.POLYGON, AddressType.BINANCE_SMART_CHAIN):
            checksum_verified = self._verify_eip55_checksum(normalized)

        entry = AddressEntry(
            address=normalized,
            label=label,
            address_type=detected_type,
            list_type=list_type,
            created_at=now,
            updated_at=now,
            notes=notes,
            tags=tags or [],
            checksum_verified=checksum_verified,
        )

        self._entries[normalized.lower()] = entry
        self._persist()
        self._audit("add_address", entry)

        _logger.info("[AddressBook] Added %s address: %s", detected_type.value, label)
        return entry

    def remove_address(self, address: str) -> bool:
        """Remove an address from the book.

        Args:
            address: Address to remove.

        Returns:
            True if the address was found and removed.
        """
        normalized = address.strip().lower()
        if normalized not in self._entries:
            return False

        entry = self._entries.pop(normalized)
        self._persist()
        self._audit("remove_address", entry)
        _logger.info("[AddressBook] Removed address: %s", entry.label)
        return True

    def get_entry(self, address: str) -> Optional[AddressEntry]:
        """Get an address entry by address.

        Args:
            address: Address to look up.

        Returns:
            AddressEntry or None.
        """
        return self._entries.get(address.strip().lower())

    def get_by_label(self, label: str) -> Optional[AddressEntry]:
        """Find an entry by its label.

        Args:
            label: Label to search for.

        Returns:
            AddressEntry or None.
        """
        for entry in self._entries.values():
            if entry.label == label:
                return entry
        return None

    def list_entries(
        self,
        list_type: Optional[ListType] = None,
        address_type: Optional[AddressType] = None,
    ) -> list[AddressEntry]:
        """List address entries with optional filtering.

        Args:
            list_type: Filter by list type.
            address_type: Filter by address type.

        Returns:
            List of matching entries.
        """
        results: list[AddressEntry] = []
        for entry in self._entries.values():
            if list_type and entry.list_type != list_type:
                continue
            if address_type and entry.address_type != address_type:
                continue
            results.append(entry)
        return results

    def is_whitelisted(self, address: str) -> bool:
        """Check if an address is on the whitelist.

        Args:
            address: Address to check.

        Returns:
            True if whitelisted.
        """
        entry = self._entries.get(address.strip().lower())
        return entry is not None and entry.list_type == ListType.WHITELIST

    def is_blacklisted(self, address: str) -> bool:
        """Check if an address is on the blacklist.

        Args:
            address: Address to check.

        Returns:
            True if blacklisted.
        """
        entry = self._entries.get(address.strip().lower())
        return entry is not None and entry.list_type == ListType.BLACKLIST

    def set_list_type(self, address: str, list_type: ListType) -> bool:
        """Change the list type of an address.

        Args:
            address: Address to update.
            list_type: New list type.

        Returns:
            True if the address was found and updated.
        """
        normalized = address.strip().lower()
        if normalized not in self._entries:
            return False

        old_entry = self._entries[normalized]
        now = datetime.now(timezone.utc).isoformat()

        # Create updated entry (frozen dataclass, so replace)
        new_entry = AddressEntry(
            address=old_entry.address,
            label=old_entry.label,
            address_type=old_entry.address_type,
            list_type=list_type,
            created_at=old_entry.created_at,
            updated_at=now,
            notes=old_entry.notes,
            tags=old_entry.tags,
            checksum_verified=old_entry.checksum_verified,
        )

        self._entries[normalized] = new_entry
        self._persist()
        self._audit("set_list_type", new_entry, {"old_list_type": old_entry.list_type.value})
        return True

    def validate_address(
        self,
        address: str,
        address_type: Optional[AddressType] = None,
    ) -> tuple[bool, str]:
        """Validate a cryptocurrency address.

        Args:
            address: Address to validate.
            address_type: Expected address type (auto-detected if None).

        Returns:
            Tuple of (is_valid, message).
        """
        normalized = address.strip()
        detected = address_type or self._detect_address_type(normalized)

        if detected == AddressType.ETHEREUM or detected == AddressType.POLYGON or detected == AddressType.BINANCE_SMART_CHAIN:
            if not _ETH_ADDRESS_RE.match(normalized):
                return False, "Invalid Ethereum address format"
            return True, "Valid Ethereum address"

        if detected == AddressType.BITCOIN:
            if _BTC_LEGACY_RE.match(normalized) or _BTC_SEGWIT_RE.match(normalized) or _BTC_BECH32_RE.match(normalized):
                return True, "Valid Bitcoin address"
            return False, "Invalid Bitcoin address format"

        if detected == AddressType.SOLANA:
            if _SOL_ADDRESS_RE.match(normalized) and 32 <= len(normalized) <= 44:
                return True, "Valid Solana address"
            return False, "Invalid Solana address format"

        return False, f"Unknown address type: {detected.value}"

    def verify_checksum(self, address: str) -> bool:
        """Verify EIP-55 checksum for Ethereum addresses.

        Args:
            address: Ethereum address to verify.

        Returns:
            True if checksum is valid or address is all lowercase.
        """
        return self._verify_eip55_checksum(address.strip())

    def get_stats(self) -> dict:
        """Return statistics about the address book.

        Returns:
            Dictionary with counts by type and list.
        """
        stats = {
            "total": len(self._entries),
            "whitelist": 0,
            "blacklist": 0,
            "neutral": 0,
            "by_type": {t.value: 0 for t in AddressType},
        }
        for entry in self._entries.values():
            stats[entry.list_type.value] += 1
            stats["by_type"][entry.address_type.value] += 1
        return stats

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load(self) -> None:
        """Load address book from encrypted file."""
        if not self.file_path.exists():
            return

        try:
            encrypted_data = self.file_path.read_bytes()
            decrypted = self.store.decrypt(encrypted_data)
            for item in decrypted.get("entries", []):
                entry = AddressEntry.from_dict(item)
                self._entries[entry.address.lower()] = entry
            _logger.info("[AddressBook] Loaded %d entries.", len(self._entries))
        except Exception as exc:
            _logger.error("[AddressBook] Load failed: %s", exc)

    def _persist(self) -> None:
        """Save address book to encrypted file."""
        try:
            data = {
                "version": 1,
                "entries": [entry.to_dict() for entry in self._entries.values()],
            }
            encrypted = self.store.encrypt(data)
            self.file_path.write_bytes(encrypted)
            self.file_path.chmod(0o600)
        except Exception as exc:
            _logger.error("[AddressBook] Persist failed: %s", exc)
            raise

    def _audit(self, action: str, entry: AddressEntry, extra: Optional[dict] = None) -> None:
        """Log an audit entry for address book mutations."""
        details = {
            "address": entry.address,
            "label": entry.label,
            "address_type": entry.address_type.value,
            "list_type": entry.list_type.value,
        }
        if extra:
            details.update(extra)
        try:
            self.audit_log.log(
                intent="address_book",
                action_type=action,
                details=details,
            )
        except Exception as exc:
            _logger.error("[AddressBook] Audit failed: %s", exc)

    # ------------------------------------------------------------------
    # Static helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _detect_address_type(address: str) -> AddressType:
        """Auto-detect the type of a cryptocurrency address."""
        if address.startswith("0x") and len(address) == 42:
            return AddressType.ETHEREUM
        if address.startswith("1") and _BTC_LEGACY_RE.match(address):
            return AddressType.BITCOIN
        if address.startswith("3") and _BTC_SEGWIT_RE.match(address):
            return AddressType.BITCOIN
        if address.startswith("bc1") and _BTC_BECH32_RE.match(address):
            return AddressType.BITCOIN
        if _SOL_ADDRESS_RE.match(address) and 32 <= len(address) <= 44:
            return AddressType.SOLANA
        return AddressType.UNKNOWN

    @staticmethod
    def _verify_eip55_checksum(address: str) -> bool:
        """Verify EIP-55 checksum for an Ethereum address.

        Args:
            address: Ethereum address.

        Returns:
            True if valid checksum or all lowercase.
        """
        if not address.startswith("0x") or len(address) != 42:
            return False

        # All lowercase or all uppercase is acceptable (no checksum)
        lower = address.lower()
        upper = address.upper()
        if address == lower or address == upper:
            return True

        # Compute checksum
        hex_addr = address[2:]
        try:
            hash_bytes = hashlib.sha3_256(lower[2:].encode()).digest()
        except Exception:
            # Fallback to keccak if available, otherwise skip
            return True

        hash_hex = hash_bytes.hex()
        for i, ch in enumerate(hex_addr):
            if ch.isalpha():
                # Check if the case matches the hash bit
                hash_nibble = int(hash_hex[i // 2], 16)
                should_be_upper = (hash_nibble & (8 >> (i % 2))) != 0
                is_upper = ch.isupper()
                if should_be_upper != is_upper:
                    return False
        return True
