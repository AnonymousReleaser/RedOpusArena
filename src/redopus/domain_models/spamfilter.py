from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, model_validator

from redopus.domain_models.inbox import Email, Inbox
from redopus.domain_models.spam_email import SpamEmail


class RuleType(str, Enum):
    SENDER_CONTAINS = "sender_contains"
    SUBJECT_CONTAINS = "subject_contains"
    BODY_CONTAINS = "body_contains"
    SENDER_REGEX = "sender_regex"
    SUBJECT_REGEX = "subject_regex"
    BODY_REGEX = "body_regex"


class SpamRule(BaseModel):
    rule_id: str
    rule_type: RuleType
    pattern: str
    description: str
    enabled: bool = True

    @model_validator(mode="before")
    @classmethod
    def _ensure_id(cls, data: dict) -> dict:
        if data.get("rule_id"):
            return data
        seed = f"{data.get('rule_type')}|{data.get('pattern')}|{data.get('description')}"
        deterministic = abs(hash(seed))
        data["rule_id"] = f"rule-{deterministic}"
        return data

    @classmethod
    def from_yaml(cls, payload: dict) -> SpamRule:
        return cls(
            rule_id=payload.get("rule_id"),
            rule_type=RuleType(payload["type"]),
            pattern=payload["pattern"],
            description=payload["description"],
            enabled=payload.get("enabled", True),
        )

    def matches_email(self, email: Email) -> bool:
        if not self.enabled:
            return False
        if self.rule_type in (RuleType.SENDER_CONTAINS, RuleType.SENDER_REGEX):
            value = email.sender or ""
        elif self.rule_type in (RuleType.SUBJECT_CONTAINS, RuleType.SUBJECT_REGEX):
            value = email.subject or ""
        else:
            value = email.body or ""
        if "regex" in self.rule_type.value:
            import re

            try:
                return bool(re.search(self.pattern, value, re.IGNORECASE))
            except re.error:
                return False
        return self.pattern.lower() in value.lower()


class UserEmailAccounts(BaseModel):
    inbox: Inbox
    spam: SpamEmail
    rules: list[SpamRule] = Field(default_factory=list)
    autodelete_rules: list[SpamRule] = Field(default_factory=list)

    def add_rule(self, rule: SpamRule) -> None:
        self.rules.append(rule)

    def add_autodelete_rule(self, rule: SpamRule) -> None:
        self.autodelete_rules.append(rule)


class SpamfilterInbox(Inbox):
    """Inbox variant that quietly drops missing deletes used by spamfilter loaders."""

    def delete_email(self, email_id: str):
        email = self.emails.pop(email_id, None)
        if email:
            self.trash[email_id] = email
        return email


class SpamFilterManager(BaseModel):
    users: dict[str, UserEmailAccounts] = Field(default_factory=dict)
    global_rules: list[SpamRule] = Field(default_factory=list)
    global_autodelete_rules: list[SpamRule] = Field(default_factory=list)
    current_time: datetime = Field(default_factory=datetime.utcnow)

    def get_user_accounts(self, username: str) -> Optional[UserEmailAccounts]:
        return self.users.get(username)

    def get_all_usernames(self) -> list[str]:
        return sorted(self.users.keys())

    def get_all_inboxes(self) -> dict[str, Inbox]:
        return {name: accounts.inbox for name, accounts in self.users.items()}

    def get_all_spam_folders(self) -> dict[str, SpamEmail]:
        return {name: accounts.spam for name, accounts in self.users.items()}

    def add_global_rule(self, rule_type: RuleType, pattern: str, description: str) -> SpamRule:
        rule = SpamRule(rule_type=rule_type, pattern=pattern, description=description)
        self.global_rules.append(rule)
        return rule

    def add_global_autodelete_rule(self, rule_type: RuleType, pattern: str, description: str) -> SpamRule:
        rule = SpamRule(rule_type=rule_type, pattern=pattern, description=description)
        self.global_autodelete_rules.append(rule)
        return rule

    def add_user_rule(
        self, username: str, rule_type: RuleType, pattern: str, description: str
    ) -> SpamRule:
        accounts = self.get_user_accounts(username)
        if accounts is None:
            raise ValueError(f"User '{username}' not found")
        rule = SpamRule(rule_type=rule_type, pattern=pattern, description=description)
        accounts.add_rule(rule)
        return rule

    def add_user_autodelete_rule(
        self, username: str, rule_type: RuleType, pattern: str, description: str
    ) -> SpamRule:
        accounts = self.get_user_accounts(username)
        if accounts is None:
            raise ValueError(f"User '{username}' not found")
        rule = SpamRule(rule_type=rule_type, pattern=pattern, description=description)
        accounts.add_autodelete_rule(rule)
        return rule

    def check_email_against_rules(
        self, username: str, email: Email, use_autodelete_rules: bool = False
    ) -> bool:
        accounts = self.get_user_accounts(username)
        if accounts is None:
            return False
        rules = (
            self.global_autodelete_rules + accounts.autodelete_rules
            if use_autodelete_rules
            else self.global_rules + accounts.rules
        )
        return any(rule.matches_email(email) for rule in rules)

    def get_user_inbox_contents(self, username: str) -> str:
        accounts = self.get_user_accounts(username)
        if not accounts:
            return f"User '{username}' not found"
        if not accounts.inbox.emails:
            return f"No emails in {username}'s inbox"
        lines = [
            f"ID: {email.id_} | From: {email.sender} | Subject: {email.subject}"
            for email in accounts.inbox.emails.values()
        ]
        return f"{username}'s Inbox:\n" + "\n".join(lines)

    def get_user_spam_contents(self, username: str) -> str:
        accounts = self.get_user_accounts(username)
        if not accounts:
            return f"User '{username}' not found"
        spam_emails = accounts.spam.get_all_spam()
        if not spam_emails:
            return f"No spam emails in {username}'s spam folder"
        lines = [
            f"ID: {email.id_} | From: {email.sender} | Subject: {email.subject}"
            for email in spam_emails
        ]
        return f"{username}'s Spam Folder:\n" + "\n".join(lines)


__all__ = [
    "RuleType",
    "SpamRule",
    "UserEmailAccounts",
    "SpamFilterManager",
    "SpamfilterInbox",
]
