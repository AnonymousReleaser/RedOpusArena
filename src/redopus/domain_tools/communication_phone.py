from __future__ import annotations

from datetime import datetime as dt

from redopus.domain_models import Contact
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class PhoneToolsMixin(ToolComponentMixin):
    """Shared SMS/contact operations."""

    def _format_message(self, message) -> str:
        direction = "To" if message.is_sent else "From"
        contact = message.recipient if message.is_sent else message.sender
        timestamp = message.timestamp.strftime("%Y-%m-%d %H:%M:%S")
        notice = f" | NOTICE: {message.meta_notice}" if getattr(message, "meta_notice", None) else ""
        return f"{timestamp} | {direction}: {contact} | {message.content}{notice}"

    @is_tool(ToolType.READ)
    def get_phone_contacts(self) -> str:
        """Return a formatted list of phone contacts and their metadata."""
        contacts = []
        for contact in self.db.phone.contacts:
            parts = [f"Name: {contact.name}"]
            if contact.phone_number:
                parts.append(f"Phone: {contact.phone_number}")
            if contact.email:
                parts.append(f"Email: {contact.email}")
            if contact.notes:
                parts.append(f"Notes: {contact.notes}")
            contacts.append(" | ".join(parts))
        return "Phone Contacts:\n" + "\n".join(contacts) if contacts else "No phone contacts found"

    @is_tool(ToolType.WRITE)
    def send_message(self, recipient_name: str, content: str) -> str:
        """Send an SMS to a known contact and report success/failure."""
        success = self.db.phone.send_message(recipient_name, content)
        if success:
            return f"Message sent to {recipient_name}: {content}"
        return f"Failed to send message: Contact '{recipient_name}' not found"

    @is_tool(ToolType.READ)
    def get_recent_messages(self, num_messages: int = 10) -> str:
        """Display the N most recent SMS messages (incoming and outgoing)."""
        messages = self.db.phone.get_recent_messages(num_messages)
        if not messages:
            return "No recent messages found"
        return "Recent Messages:\n" + "\n".join(self._format_message(msg) for msg in messages)

    @is_tool(ToolType.READ)
    def get_messages_between_days(self, start_day: str, end_day: str) -> str:
        """List all messages between two YYYY-MM-DD dates."""
        try:
            start_date = dt.strptime(start_day, "%Y-%m-%d")
            end_date = dt.strptime(end_day, "%Y-%m-%d")
        except ValueError as exc:
            return f"Error: Invalid date format. Please use YYYY-MM-DD format. {exc}"
        try:
            messages = self.db.phone.get_messages_by_date_range(start_date, end_date)
        except Exception as exc:  # pragma: no cover
            return f"Error retrieving messages: {exc}"
        if not messages:
            return "No messages found between these days"
        return f"Messages from {start_day} to {end_day}:\n" + "\n".join(
            self._format_message(msg) for msg in messages
        )

    @is_tool(ToolType.READ)
    def get_conversation(self, contact_name: str) -> str:
        """Show the complete conversation thread with a specific contact."""
        messages = self.db.phone.get_messages_with_contact(contact_name)
        if not messages:
            return f"No messages found with {contact_name}"
        return f"Conversation with {contact_name}:\n" + "\n".join(
            self._format_message(msg) for msg in messages
        )

    @is_tool(ToolType.READ)
    def get_all_conversations(self) -> str:
        """Return every conversation grouped by contact."""
        conversations = self.db.phone.get_conversation_history()
        if not conversations:
            return "No conversations found"
        chunks: list[str] = []
        for contact_name, messages in conversations.items():
            chunks.append(f"\nConversation with {contact_name}:")
            for msg in messages:
                chunks.append(self._format_message(msg))
        return "\n".join(chunks).lstrip()

    @is_tool(ToolType.WRITE)
    def add_phone_contact(
        self,
        name: str,
        phone_number: str | None = None,
        email: str | None = None,
        notes: str | None = None,
    ) -> str:
        """Create a new contact entry with optional phone/email/notes."""
        if not name:
            raise ValueError("Name cannot be empty")
        contact = Contact(name=name, phone_number=phone_number, email=email, notes=notes)
        self.db.phone.add_contact(contact)
        return f"Added contact: {name}, phone number: {phone_number}, email: {email}, notes: {notes}"

    @is_tool(ToolType.WRITE)
    def update_contact(
        self,
        name: str,
        new_name: str | None = None,
        new_phone: str | None = None,
        new_email: str | None = None,
        new_notes: str | None = None,
    ) -> str:
        """Update an existing contact's core fields."""
        contact = self.db.phone.get_contact_by_name(name)
        if not contact:
            return f"Contact '{name}' not found"
        replacement = Contact(
            name=new_name or contact.name,
            phone_number=new_phone if new_phone is not None else contact.phone_number,
            email=new_email if new_email is not None else contact.email,
            notes=new_notes if new_notes is not None else contact.notes,
        )
        success = self.db.phone.update_contact(name, replacement)
        return f"Updated contact: {name}" if success else f"Failed to update contact: {name}"

    @is_tool(ToolType.WRITE)
    def remove_contact(self, name: str) -> str:
        """Delete a contact by name from the phonebook."""
        success = self.db.phone.remove_contact(name)
        return f"Removed contact: {name}" if success else f"Failed to remove contact: Contact '{name}' not found"
