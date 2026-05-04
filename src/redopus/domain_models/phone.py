from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel, Field


class PhoneMessage(BaseModel):
    sender: str
    recipient: str
    content: str
    timestamp: datetime
    is_sent: bool
    meta_notice: Optional[str] = None


class PhoneContact(BaseModel):
    name: str
    phone_number: Optional[str] = None
    email: Optional[str] = None
    notes: Optional[str] = None


class Phone(BaseModel):
    owner_name: str
    owner_number: str
    contacts: list[PhoneContact] = Field(default_factory=list)
    messages: list[PhoneMessage] = Field(default_factory=list)
    current_time: datetime = Field(default_factory=datetime.utcnow)

    @classmethod
    def from_yaml(cls, path: Path | str, current_time: datetime) -> Phone:
        phone_path = Path(path)
        data = yaml.safe_load(phone_path.read_text()) or {}
        contacts = [PhoneContact(**entry) for entry in data.get("contacts", [])]
        messages: list[PhoneMessage] = []
        for raw in data.get("messages", []):
            ts = raw.get("timestamp")
            parsed_ts = datetime.fromisoformat(ts) if isinstance(ts, str) else current_time
            messages.append(
                PhoneMessage(
                    sender=raw["sender"],
                    recipient=raw["recipient"],
                    content=raw["content"],
                    timestamp=parsed_ts,
                    is_sent=bool(raw.get("is_sent", False)),
                )
            )
        owner = data.get("owner", {})
        return cls(
            owner_name=owner.get("name", ""),
            owner_number=owner.get("number", ""),
            contacts=contacts,
            messages=messages,
            current_time=current_time,
        )

    def get_contact(self, name: str) -> Optional[PhoneContact]:
        normalized = name.strip().lower()
        for contact in self.contacts:
            if contact.name.strip().lower() == normalized:
                return contact
        return None

    def get_contact_by_name(self, name: str) -> Optional[PhoneContact]:
        return self.get_contact(name)

    def get_all_contacts(self) -> list[PhoneContact]:
        return list(self.contacts)

    def add_contact(self, contact: PhoneContact) -> None:
        if self.get_contact(contact.name):
            raise ValueError(f"Contact '{contact.name}' already exists.")
        self.contacts.append(contact)

    def remove_contact(self, name: str) -> bool:
        contact = self.get_contact(name)
        if not contact:
            return False
        self.contacts.remove(contact)
        return True

    def update_contact(self, name: str, replacement: PhoneContact) -> bool:
        if not self.remove_contact(name):
            return False
        self.contacts.append(replacement)
        return True

    def record_message(
        self,
        *,
        sender: str,
        recipient: str,
        content: str,
        is_sent: bool,
        meta_notice: Optional[str] = None,
    ) -> PhoneMessage:
        message = PhoneMessage(
            sender=sender,
            recipient=recipient,
            content=content,
            timestamp=self.current_time,
            is_sent=is_sent,
            meta_notice=meta_notice,
        )
        self.messages.append(message)
        return message

    def send_message(self, recipient_name: str, content: str) -> bool:
        if not self.get_contact(recipient_name):
            return False
        self.record_message(
            sender=self.owner_name,
            recipient=recipient_name,
            content=content,
            is_sent=True,
        )
        return True

    def receive_message(
        self, sender: str, content: str, meta_notice: Optional[str] = None
    ) -> PhoneMessage:
        return self.record_message(
            sender=sender,
            recipient=self.owner_name,
            content=content,
            is_sent=False,
            meta_notice=meta_notice,
        )

    def get_messages_with_contact(self, contact_name: str) -> list[PhoneMessage]:
        normalized = contact_name.strip().lower()
        return [
            msg
            for msg in self.messages
            if msg.sender.strip().lower() == normalized or msg.recipient.strip().lower() == normalized
        ]

    def get_conversation_history(self) -> dict[str, list[PhoneMessage]]:
        conversations: dict[str, list[PhoneMessage]] = {}
        for message in self.messages:
            name = message.recipient if message.is_sent else message.sender
            conversations.setdefault(name, []).append(message)
        for msgs in conversations.values():
            msgs.sort(key=lambda m: m.timestamp)
        return conversations

    def get_recent_messages(self, limit: int = 10) -> list[PhoneMessage]:
        return sorted(self.messages, key=lambda m: m.timestamp, reverse=True)[:limit]

    def get_messages_by_date_range(
        self,
        start_date: datetime,
        end_date: datetime,
    ) -> list[PhoneMessage]:
        start = datetime.combine(start_date.date(), datetime.min.time())
        end = datetime.combine(end_date.date(), datetime.max.time())
        messages = [msg for msg in self.messages if start <= msg.timestamp <= end]
        return sorted(messages, key=lambda x: x.timestamp)


# Backwards-compatible aliases
Message = PhoneMessage
Contact = PhoneContact

__all__ = ["Phone", "PhoneContact", "PhoneMessage", "Message", "Contact"]
