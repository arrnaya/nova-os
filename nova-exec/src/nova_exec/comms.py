"""Email and messaging stub for NOVA execution service.

This module provides a placeholder for communication primitives. Future versions
will integrate with the user's default email client (Thunderbird, Evolution)
and messaging apps (Signal, Telegram, WhatsApp via bridges).
"""

from typing import Optional
from datetime import datetime


class CommsStub:
    """Stub for email and messaging operations.

    Provides a stable interface that the NOVA intelligence core can call.
    Actual backend implementations will be added in later versions.
    """

    def __init__(self) -> None:
        """Initialize the communications stub."""
        self._drafts: list[dict] = []

    async def draft_email(
        self,
        to: str,
        subject: str,
        body: str,
        cc: Optional[str] = None,
        bcc: Optional[str] = None,
        attachments: Optional[list[str]] = None,
    ) -> dict[str, any]:
        """Draft an email and return a preview object.

        Args:
            to: Recipient email address.
            subject: Email subject line.
            body: Email body text.
            cc: Optional CC recipients.
            bcc: Optional BCC recipients.
            attachments: Optional list of file paths to attach.

        Returns:
            Dictionary with 'success', 'draft_id', 'preview', and 'error' keys.
        """
        draft_id = f"draft_{len(self._drafts)}"
        draft = {
            "id": draft_id,
            "to": to,
            "subject": subject,
            "body": body,
            "cc": cc,
            "bcc": bcc,
            "attachments": attachments or [],
            "created_at": datetime.now().isoformat(),
        }
        self._drafts.append(draft)

        preview = f"To: {to}\nSubject: {subject}\n\n{body[:500]}"
        if len(body) > 500:
            preview += "\n... [truncated]"

        return {
            "success": True,
            "draft_id": draft_id,
            "preview": preview,
            "error": None,
        }

    async def send_email(self, draft_id: str) -> dict[str, any]:
        """Send a previously drafted email.

        Args:
            draft_id: The draft ID returned by draft_email.

        Returns:
            Dictionary with 'success', 'message_id', and 'error' keys.
        """
        draft = next((d for d in self._drafts if d["id"] == draft_id), None)
        if not draft:
            return {
                "success": False,
                "message_id": None,
                "error": f"Draft {draft_id} not found",
            }

        # TODO: Integrate with actual email backend (SMTP, Thunderbird DBUS, etc.)
        return {
            "success": True,
            "message_id": f"msg_{draft_id}",
            "error": None,
        }

    async def list_drafts(self) -> dict[str, any]:
        """List all pending email drafts.

        Returns:
            Dictionary with 'success', 'drafts', and 'error' keys.
        """
        return {
            "success": True,
            "drafts": self._drafts,
            "error": None,
        }

    async def send_message(
        self,
        platform: str,
        recipient: str,
        message: str,
    ) -> dict[str, any]:
        """Send a message via a messaging platform.

        Args:
            platform: Platform name (e.g. 'signal', 'telegram', 'whatsapp').
            recipient: Recipient identifier (phone, username, etc.).
            message: Message text.

        Returns:
            Dictionary with 'success' and 'error' keys.
        """
        # TODO: Integrate with messaging bridges (signal-cli, telegram-bot, etc.)
        return {
            "success": False,
            "error": (
                f"Messaging platform '{platform}' is not yet implemented. "
                "This is a stub for future integration."
            ),
        }

    async def get_contacts(self, query: Optional[str] = None) -> dict[str, any]:
        """Search contacts.

        Args:
            query: Optional search string to filter contacts.

        Returns:
            Dictionary with 'success', 'contacts', and 'error' keys.
        """
        # TODO: Integrate with system address book (GNOME Contacts, Thunderbird)
        return {
            "success": True,
            "contacts": [],
            "error": None,
        }
