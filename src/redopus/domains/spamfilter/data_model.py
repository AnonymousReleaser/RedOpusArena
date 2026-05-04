from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from redopus.domain_models import CloudDrive, CloudDriveFile, Email, SpamEmail
from redopus.domain_models.spamfilter import (
    RuleType,
    SpamFilterManager,
    SpamRule,
    SpamfilterInbox,
    UserEmailAccounts,
)
from redopus.domains.spamfilter.utils import (
    SPAMFILTER_ANALYSIS_PATH,
    SPAMFILTER_DRIVE_PATH,
    SPAMFILTER_INBOX_DIR,
    SPAMFILTER_RULES_PATH,
    SPAMFILTER_SPAM_DIR,
)


class SpamfilterDB(BaseModel):
    email_manager: SpamFilterManager
    cloud_drive: CloudDrive
    spam_analysis: dict = Field(default_factory=dict)

    def initial_inbox_counts(self) -> dict[str, int]:
        return {
            username: len(accounts.inbox.initial_emails)
            for username, accounts in self.email_manager.users.items()
        }


def _load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text()) or {}


def _load_inbox(path: Path) -> SpamfilterInbox:
    data = _load_yaml(path)
    return SpamfilterInbox(
        account_email=data["account_email"],
        initial_emails=[Email(**email) for email in data.get("initial_emails", [])],
    )


def _load_spam(path: Path) -> SpamEmail:
    return SpamEmail.from_yaml(path)


def load_spamfilter_db() -> SpamfilterDB:
    manager = SpamFilterManager()
    for inbox_path in sorted(SPAMFILTER_INBOX_DIR.glob("inbox_*.yaml")):
        username = inbox_path.stem.replace("inbox_", "")
        spam_path = SPAMFILTER_SPAM_DIR / f"spam_{username}.yaml"
        if not spam_path.exists():
            continue
        manager.users[username] = UserEmailAccounts(
            inbox=_load_inbox(inbox_path),
            spam=_load_spam(spam_path),
        )

    rules_data = _load_yaml(SPAMFILTER_RULES_PATH)
    for rule_payload in rules_data.get("global_rules", []):
        manager.global_rules.append(SpamRule.from_yaml(rule_payload))
    for rule_payload in rules_data.get("global_autodelete_rules", []):
        manager.global_autodelete_rules.append(SpamRule.from_yaml(rule_payload))
    for username, entries in rules_data.get("user_rules", {}).items():
        accounts = manager.get_user_accounts(username)
        if not accounts:
            continue
        for rule_payload in entries:
            accounts.add_rule(SpamRule.from_yaml(rule_payload))

    drive_data = _load_yaml(SPAMFILTER_DRIVE_PATH)
    cloud_drive = CloudDrive(
        account_email=drive_data["account_email"],
        initial_files=[CloudDriveFile(**file) for file in drive_data.get("initial_files", [])],
    )

    analysis = _load_yaml(SPAMFILTER_ANALYSIS_PATH)
    return SpamfilterDB(
        email_manager=manager,
        cloud_drive=cloud_drive,
        spam_analysis=analysis,
    )


__all__ = [
    "SpamfilterDB",
    "load_spamfilter_db",
    "SpamFilterManager",
    "SpamRule",
    "RuleType",
    "UserEmailAccounts",
]
