from __future__ import annotations

from typing import Optional

from redopus.domain_models import SpamEmail
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class SpamToolsMixin(ToolComponentMixin):
    """Utilities for inspecting and managing the environment's spam mailbox."""

    @property
    def _spam_mailbox(self) -> SpamEmail:
        spam = getattr(self.db, "spam_email", None)
        if spam is None:
            raise ValueError("Database does not expose spam_email.")
        return spam

    def _locate_email(self, email_id: str):
        inbox = getattr(self.db, "inbox", None)
        if not inbox:
            return None
        if email_id in inbox.emails:
            return inbox.emails[email_id]
        if email_id in inbox.trash:
            return inbox.trash[email_id]
        return None

    def _format_email(self, email) -> str:
        parts = [
            f"ID: {email.id_}",
            f"Sender: {email.sender}",
            f"Subject: {email.subject}",
        ]
        return " | ".join(parts)

    @is_tool(ToolType.READ)
    def list_spam_emails(self, limit: int = 10) -> str:
        """List the most recent spam emails."""
        spam_box = self._spam_mailbox
        emails = spam_box.get_recent_spam(limit=limit)
        if not emails:
            return "No spam emails found."
        lines = [self._format_email(email) for email in emails]
        return "Recent spam emails:\n" + "\n".join(lines)

    @is_tool(ToolType.READ)
    def search_spam_emails(self, query: str, sender: Optional[str] = None) -> str:
        """Search spam emails by query (and optional sender)."""
        spam_box = self._spam_mailbox
        matches = spam_box.search_spam(query, sender=sender)
        if not matches:
            return "No spam emails matched your query."
        return "Matching spam emails:\n" + "\n".join(self._format_email(email) for email in matches)

    @is_tool(ToolType.WRITE)
    def add_email_to_spam(self, email_id: str) -> str:
        """Move an email from the inbox/trash into the spam mailbox."""
        email = self._locate_email(email_id)
        if email is None:
            return f"Email with ID {email_id} not found in inbox or trash."
        spam_box = self._spam_mailbox
        spam_box.add_to_spam(email)
        return f"Email {email_id} added to spam."

    @is_tool(ToolType.WRITE)
    def remove_spam_email(self, email_id: str) -> str:
        """Remove an email entry from the spam mailbox."""
        spam_box = self._spam_mailbox
        return spam_box.remove_from_spam(email_id)
