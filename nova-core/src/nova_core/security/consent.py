"""Cloud consent manager — manages user consent for cloud AI processing."""

from enum import Enum
from typing import Dict, Set


class DataType(Enum):
    """Types of data that may be sent to cloud AI."""

    SCREEN_CONTENT = "screen_content"
    FILE_CONTENT = "file_content"
    CLIPBOARD = "clipboard"
    CALENDAR = "calendar"
    EMAIL = "email"
    LOCATION = "location"


class ConsentManager:
    """Manages user consent for sending data to cloud AI.

    By default, no data is allowed to leave the local machine. The user
    must explicitly grant consent for each data type before it is shared
    with cloud APIs like Anthropic Claude.
    """

    def __init__(self, allowed_types: Set[DataType] = None) -> None:
        self.allowed_types = allowed_types or set()

    def can_send_to_cloud(self, data_type: DataType) -> bool:
        """Check if a data type is allowed to be sent to cloud AI.

        Args:
            data_type: Data type to check.

        Returns:
            True if the user has consented to sharing this data type.
        """
        return data_type in self.allowed_types

    def grant(self, data_type: DataType) -> None:
        """Grant consent for a data type.

        Args:
            data_type: Data type to allow.
        """
        self.allowed_types.add(data_type)

    def revoke(self, data_type: DataType) -> None:
        """Revoke consent for a data type.

        Args:
            data_type: Data type to disallow.
        """
        self.allowed_types.discard(data_type)

    def strip_sensitive(self, context: dict) -> dict:
        """Remove unconsented data from a context dictionary.

        Args:
            context: Raw context dictionary.

        Returns:
            Cleaned context with sensitive data replaced by placeholders.
        """
        cleaned = {}
        for key, value in context.items():
            if key == "screen" and not self.can_send_to_cloud(DataType.SCREEN_CONTENT):
                cleaned[key] = "[Screen content not shared — local only]"
            elif key == "files" and not self.can_send_to_cloud(DataType.FILE_CONTENT):
                cleaned[key] = "[File content not shared]"
            elif key == "clipboard" and not self.can_send_to_cloud(DataType.CLIPBOARD):
                cleaned[key] = "[Clipboard content not shared]"
            elif key == "calendar" and not self.can_send_to_cloud(DataType.CALENDAR):
                cleaned[key] = "[Calendar not shared]"
            elif key == "email" and not self.can_send_to_cloud(DataType.EMAIL):
                cleaned[key] = "[Email content not shared]"
            else:
                cleaned[key] = value
        return cleaned
