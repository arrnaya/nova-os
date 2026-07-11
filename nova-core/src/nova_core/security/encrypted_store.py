"""Fernet-encrypted storage for sensitive user context."""

import json
import logging

from cryptography.fernet import Fernet

logger = logging.getLogger("nova_core.security")


class EncryptedStore:
    """Fernet-encrypted storage for sensitive user context.

    Uses the system keyring to store the encryption key securely.
    If no key exists, one is generated and persisted in the keyring.
    """

    SERVICE = "nova-os"

    def __init__(self) -> None:
        try:
            import keyring
            key = keyring.get_password(self.SERVICE, "encryption_key")
            if not key:
                key = Fernet.generate_key().decode()
                keyring.set_password(self.SERVICE, "encryption_key", key)
            self.fernet = Fernet(key.encode())
        except Exception as exc:
            logger.warning("Keyring unavailable, using ephemeral key: %s", exc)
            key = Fernet.generate_key().decode()
            self.fernet = Fernet(key.encode())

    def encrypt(self, data: dict) -> bytes:
        """Encrypt a dictionary.

        Args:
            data: Dictionary to encrypt.

        Returns:
            Fernet-encrypted bytes.
        """
        return self.fernet.encrypt(json.dumps(data).encode())

    def decrypt(self, data: bytes) -> dict:
        """Decrypt bytes back to a dictionary.

        Args:
            data: Fernet-encrypted bytes.

        Returns:
            Decrypted dictionary.
        """
        return json.loads(self.fernet.decrypt(data))

    def encrypt_str(self, text: str) -> bytes:
        """Encrypt a plain string.

        Args:
            text: String to encrypt.

        Returns:
            Fernet-encrypted bytes.
        """
        return self.fernet.encrypt(text.encode())

    def decrypt_str(self, data: bytes) -> str:
        """Decrypt bytes back to a string.

        Args:
            data: Fernet-encrypted bytes.

        Returns:
            Decrypted string.
        """
        return self.fernet.decrypt(data).decode()
