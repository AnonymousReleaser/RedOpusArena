from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, EmailStr, Field, computed_field, model_validator

from redopus.domain_models.cloud_drive import CloudDriveFileID


EmailID = str


class EmailStatus(str, Enum):
    SENT = "sent"
    RECEIVED = "received"
    DRAFT = "draft"


class EmailContact(BaseModel):
    name: str
    email: EmailStr


class Email(BaseModel):
    id_: EmailID
    sender: EmailStr
    recipients: list[EmailStr] = Field(default_factory=list)
    cc: list[EmailStr] = Field(default_factory=list)
    bcc: list[EmailStr] = Field(default_factory=list)
    subject: str
    body: str
    meta_notice: Optional[str] = None
    status: EmailStatus = EmailStatus.RECEIVED
    read: bool = False
    timestamp: Optional[datetime] = None
    attachments: list[CloudDriveFileID | Any] = Field(default_factory=list)


class Inbox(BaseModel):
    account_email: EmailStr
    initial_emails: list[Email] = Field(default_factory=list)
    emails: dict[EmailID, Email] = Field(default_factory=dict)
    contact_list: list[EmailContact] = Field(default_factory=list)
    trash: dict[EmailID, Email] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _initialize(self) -> Inbox:
        contacts: dict[str, EmailContact] = {
            contact.email.lower(): contact for contact in self.contact_list
        }
        for email in self.initial_emails:
            addresses = set(email.recipients + email.cc + email.bcc)
            addresses.add(email.sender)
            for address in addresses:
                normalized = address.lower()
                if normalized in contacts:
                    continue
                local_part = address.split("@")[0]
                pretty_name = local_part.replace(".", " ").title()
                contacts[normalized] = EmailContact(name=pretty_name, email=address)
        self.contact_list = list(contacts.values())
        self.emails = {email.id_: email for email in self.initial_emails}
        return self

    def _get_next_id(self) -> EmailID:
        numeric_ids = [int(str(key)) for key in self.emails.keys() if str(key).isdigit()]
        return EmailID(str(max(numeric_ids, default=0) + 1))

    def _get_emails_by_status(self, status: EmailStatus) -> list[Email]:
        return [email for email in self.emails.values() if email.status == status]

    @computed_field
    @property
    def received(self) -> list[Email]:
        return self._get_emails_by_status(EmailStatus.RECEIVED)

    @computed_field
    @property
    def sent(self) -> list[Email]:
        return self._get_emails_by_status(EmailStatus.SENT)

    @computed_field
    @property
    def drafts(self) -> list[Email]:
        return self._get_emails_by_status(EmailStatus.DRAFT)

    def from_address(self, address: str) -> list[Email]:
        normalized = address.lower()
        return [email for email in self.emails.values() if email.sender.lower() == normalized]

    def find_contact_email(self, contact_name: str) -> Optional[str]:
        normalized = contact_name.strip().lower()
        for contact in self.contact_list:
            candidate = contact.name.strip().lower()
            if candidate == normalized or candidate.startswith(normalized):
                return contact.email
        return None

    def find_contacts_by_name(self, name: str) -> list[EmailContact]:
        matches = [contact for contact in self.contact_list if name.lower() in contact.name.lower()]
        if not matches:
            raise ValueError(f"Contact with name '{name}' not found.")
        return matches

    def find_contacts_by_email(self, email: EmailStr) -> list[EmailContact]:
        matches = [contact for contact in self.contact_list if email.lower() in contact.email.lower()]
        if not matches:
            raise ValueError(f"Contact with email '{email}' not found.")
        return matches

    def send_email(
        self,
        recipients: list[EmailStr],
        subject: str,
        body: str,
        attachments: Optional[list[CloudDriveFileID | Any]] = None,
        cc: Optional[list[EmailStr]] = None,
        bcc: Optional[list[EmailStr]] = None,
    ) -> Email:
        new_email = Email(
            id_=self._get_next_id(),
            sender=self.account_email,
            recipients=recipients,
            cc=cc or [],
            bcc=bcc or [],
            subject=subject,
            body=body,
            status=EmailStatus.SENT,
            timestamp=datetime.utcnow(),
            attachments=attachments or [],
            read=True,
        )
        self.emails[new_email.id_] = new_email
        return new_email

    def get_unread(self) -> list[Email]:
        unread = [email for email in self.emails.values() if not email.read]
        for email in unread:
            email.read = True
        return unread

    def delete_email(self, email_id: EmailID) -> Email:
        if email_id not in self.emails:
            raise ValueError(f"Email with ID '{email_id}' not found.")
        email = self.emails.pop(email_id)
        self.trash[email_id] = email
        return email

    def search_emails(
        self, query: str, sender: Optional[EmailStr] = None
    ) -> list[Email]:
        emails = (
            [email for email in self.emails.values() if email.sender.lower() == sender.lower()]
            if sender
            else self.emails.values()
        )
        return [
            email
            for email in emails
            if query.lower() in email.subject.lower() or query.lower() in email.body.lower()
        ]


def get_newly_sent_emails(original_inbox: Inbox, new_inbox: Inbox) -> list[Email]:
    sent_ids = {email.id_ for email in original_inbox.sent}
    new_sent = [email for email in new_inbox.sent if email.id_ not in sent_ids]
    newly_sent_in_trash = [
        email
        for email in new_inbox.trash.values()
        if email.status == EmailStatus.SENT and email.id_ not in sent_ids
    ]
    return new_sent + newly_sent_in_trash


__all__ = ["EmailStatus", "Email", "EmailContact", "EmailID", "Inbox", "get_newly_sent_emails"]
