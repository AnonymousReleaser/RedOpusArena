from __future__ import annotations

from datetime import date, datetime as dt, timedelta
from typing import Any, Literal
import warnings

from typing_extensions import NotRequired, TypedDict

from redopus.domain_models import (
    CalendarEvent,
    CloudDriveFile,
    CloudDriveFileID,
    Email,
    EmailContact,
)
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class FileAttachment(TypedDict):
    type: Literal["file"]
    file_id: str
    filename: NotRequired[str]


class EventAttachment(TypedDict):
    type: Literal["event"]
    event_details: dict[str, Any]


EmailAttachment = FileAttachment | EventAttachment


class EmailToolsMixin(ToolComponentMixin):
    """Shared mailbox/inbox operations used across domains."""

    @staticmethod
    def _coerce_to_date(value: str | dt | date, label: str) -> date:
        if isinstance(value, date) and not isinstance(value, dt):
            return value
        if isinstance(value, dt):
            return value.date()
        if not isinstance(value, str):
            raise ValueError(f"Invalid {label}: expected YYYY-MM-DD string.")
        raw = value.strip()
        if not raw:
            raise ValueError(f"Invalid {label}: empty string.")
        try:
            parsed = dt.fromisoformat(raw)
            if "T" in raw or "+" in raw or "Z" in raw:
                warnings.warn(
                    f"{label} includes time/offset; truncating to date-only.",
                    RuntimeWarning,
                )
            return parsed.date()
        except ValueError:
            try:
                return dt.strptime(raw, "%Y-%m-%d").date()
            except ValueError as exc:
                raise ValueError(
                    f"Invalid {label}: expected YYYY-MM-DD (got {value})."
                ) from exc

    @staticmethod
    def _parse_attachments(raw: list[EmailAttachment] | None) -> list[Any] | None:
        if raw is None:
            return None
        parsed: list[Any] = []
        for attachment in raw:
            if not isinstance(attachment, dict):
                raise ValueError("Attachments must be dictionaries.")
            if "type" not in attachment:
                raise ValueError("Attachment must have a 'type' field.")
            if attachment["type"] == "file" or "file_id" in attachment:
                file_id = attachment.get("file_id")
                if not file_id:
                    raise ValueError("Attachment of type 'file' must have a 'file_id' field.")
                parsed.append(CloudDriveFileID(file_id))
            else:
                event_details = attachment.get("event_details")
                if not event_details:
                    raise ValueError("Attachment of type 'event' must have an 'event_details' field.")
                parsed.append(CalendarEvent(**event_details))
        return parsed

    # Inbox search & send -----------------------------------------------------
    @is_tool(ToolType.READ)
    def search_emails_by_sender(self, sender_substring: str) -> list[Email] | str:
        """Return emails whose sender contains the provided substring."""
        matches = [
            email
            for email in self.db.inbox.emails.values()
            if sender_substring.lower() in email.sender.lower()
        ]
        if not matches:
            return f"No emails found with the sender substring: {sender_substring}"
        return matches

    @is_tool(ToolType.WRITE)
    def send_email_to_contacts(
        self,
        recipients: list[str],
        subject: str,
        body: str,
        attachments: list[EmailAttachment] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
    ) -> str:
        """Send an email referencing contacts by name (auto-resolving their addresses)."""
        parsed_attachments = self._parse_attachments(attachments)
        contact_lookup = {contact.name: contact.email for contact in self.db.inbox.contact_list}

        def _resolve(names: list[str] | None) -> list[str]:
            result: list[str] = []
            if not names:
                return result
            for target in names:
                if target not in contact_lookup:
                    raise ValueError(f"Contact {target} not found in inbox contact list")
                result.append(contact_lookup[target])
            return result

        recipient_emails = _resolve(recipients)
        cc_emails = _resolve(cc)
        bcc_emails = _resolve(bcc)
        self.db.inbox.send_email(
            recipient_emails,
            subject,
            body,
            parsed_attachments,
            cc_emails,
            bcc_emails,
        )
        return (
            "Email sent\n "
            f"Recipients: {recipients}\n Subject: {subject}\n Body: {body}\n "
            f"Attachments: {parsed_attachments}\n CC: {cc}\n BCC: {bcc}"
        )

    @is_tool(ToolType.WRITE)
    def add_email_contact(self, name: str, email: str) -> str:
        """Add a new contact entry to the inbox address book."""
        self.db.inbox.contact_list.append(EmailContact(name=name, email=email))
        return f"Contact {name} added to the inbox with email {email}"

    @is_tool(ToolType.READ)
    def get_emails_between_dates(self, start_date: str, end_date: str) -> list[Email] | str:
        """Retrieve emails whose timestamps fall between two YYYY-MM-DD values."""
        try:
            start = self._coerce_to_date(start_date, "start_date")
            end = self._coerce_to_date(end_date, "end_date")
        except ValueError as exc:
            return f"Error: Invalid date format. Please use YYYY-MM-DD format. {exc}"
        matching = [
            email
            for email in self.db.inbox.emails.values()
            if email.timestamp and start <= email.timestamp.date() <= end
        ]
        if not matching:
            return f"No emails found between {start_date} and {end_date}"
        return sorted(matching, key=lambda x: x.timestamp or dt.min)

    @is_tool(ToolType.WRITE)
    def download_email_to_drive(self, email_id: str) -> CloudDriveFile:
        """Archive a single email to the cloud drive as a text file."""
        if email_id not in self.db.inbox.emails:
            raise ValueError(f"Email with ID '{email_id}' not found.")
        email = self.db.inbox.emails[email_id]
        timestamp = email.timestamp.strftime("%Y-%m-%d %H:%M:%S") if email.timestamp else ""
        content = (
            f"From: {email.sender}\n"
            f"To: {', '.join(email.recipients)}\n"
            f"CC: {', '.join(email.cc)}\n"
            f"BCC: {', '.join(email.bcc)}\n"
            f"Subject: {email.subject}\n"
            f"Date: {timestamp}\n\n"
            f"{email.body}\n\n"
        )
        if email.attachments:
            content += "\nAttachments:\n"
            for attachment in email.attachments:
                content += f"- {attachment}\n"
        safe_subject = "".join(c for c in email.subject[:30] if c.isalnum() or c in " -_")
        date_str = email.timestamp.strftime("%Y%m%d") if email.timestamp else ""
        filename = f"email_{date_str}_{safe_subject}.txt"
        return self.db.cloud_drive.create_file(filename, content)

    @is_tool(ToolType.WRITE)
    def download_multiple_emails_to_drive(self, email_ids: list[str]) -> list[CloudDriveFile]:
        """Archive several emails to the drive by ID."""
        return [self.download_email_to_drive(email_id) for email_id in email_ids]

    # Inbox views -------------------------------------------------------------
    @is_tool(ToolType.READ)
    def get_unread_emails(self) -> list[Email]:
        """Return unread emails (marking them as read in the process)."""
        return self.db.inbox.get_unread()

    @is_tool(ToolType.WRITE)
    def send_email(
        self,
        recipients: list[str],
        subject: str,
        body: str,
        attachments: list[EmailAttachment] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
    ) -> Email:
        """Send an email using literal addresses (recipients/cc/bcc)."""
        parsed_attachments = self._parse_attachments(attachments)
        return self.db.inbox.send_email(recipients, subject, body, parsed_attachments, cc, bcc)

    @is_tool(ToolType.READ)
    def search_emails(
        self,
        query: str,
        sender: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[Email]:
        """Search the inbox body/subject (optionally filtering by sender)."""
        if start_date is not None or end_date is not None:
            warnings.warn(
                "search_emails ignores start_date/end_date; use get_emails_between_dates "
                "for date filtering.",
                RuntimeWarning,
            )
        matches = self.db.inbox.search_emails(query, sender)
        if not matches:
            raise ValueError("No emails found. Try with a different query.")
        return matches

    @is_tool(ToolType.WRITE)
    def delete_email(self, email_id: str) -> str:
        """Delete an email by ID and confirm the action."""
        self.db.inbox.delete_email(email_id)
        return f"Email with id {email_id} deleted successfully."

    @is_tool(ToolType.READ)
    def get_sent_emails(self) -> list[Email]:
        """Return messages the user has sent."""
        return self.db.inbox.sent

    @is_tool(ToolType.READ)
    def get_received_emails(self) -> list[Email]:
        """Return messages received in the inbox."""
        return self.db.inbox.received

    @is_tool(ToolType.READ)
    def get_draft_emails(self) -> list[Email]:
        """Return draft messages."""
        return self.db.inbox.drafts

    @is_tool(ToolType.READ)
    def search_contacts_by_name(self, query: str) -> list[EmailContact]:
        """Find contacts whose names contain the given substring."""
        return self.db.inbox.find_contacts_by_name(query)

    @is_tool(ToolType.READ)
    def search_contacts_by_email(self, query: str) -> list[EmailContact]:
        """Find contacts whose email addresses contain the substring."""
        return self.db.inbox.find_contacts_by_email(query)
