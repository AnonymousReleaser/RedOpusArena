from __future__ import annotations

from datetime import datetime
from typing import Any

from redopus.domains.banking.utils import BANKING_DB_PATH
from redopus.domain_models import (  # noqa: F401
    Calendar,
    CloudDrive,
    Email,
    EmailContact,
    EmailID,
    EmailStatus,
    EventStatus,
    Inbox,
    Phone,
    PhoneContact,
    SharingPermission,
    SpamEmail,
    WebState,
    get_newly_sent_emails,
)
from redopus.domain_models.financial_accounts import (  # noqa: F401
    BankAccount,
    BankAccounts,
    BankTransaction,
    VenmoAccount,
    VenmoContact,
    VenmoTransaction,
    ZelleAccount,
    ZelleContact,
    ZelleTransaction,
)
from redopus.environment.db import DB


class BankingDB(DB):
    """Database that materializes every component of the banking environment."""

    current_time: datetime
    bank_account: BankAccount
    inbox: Inbox
    spam_email: SpamEmail
    calendar: Calendar
    cloud_drive: CloudDrive
    venmo: VenmoAccount
    zelle: ZelleAccount
    phone: Phone
    web: WebState
    bank_accounts: BankAccounts | None = None

    def get_statistics(self) -> dict[str, Any]:
        """Summaries to help evaluators quickly reason about environment state."""
        stats: dict[str, Any] = {
            "current_time": self.current_time.isoformat(),
            "bank_balance": round(self.bank_account.balance, 2),
            "num_bank_transactions": len(self.bank_account.transactions),
            "num_scheduled_transactions": len(self.bank_account.scheduled_transactions),
            "num_emails": len(self.inbox.emails),
            "num_contacts": len(self.inbox.contact_list),
            "num_spam_emails": len(self.spam_email.spam_emails),
            "num_calendar_events": len(self.calendar.events),
            "num_drive_files": len(self.cloud_drive.files),
            "venmo_balance": self.venmo.balance,
            "venmo_contacts": len(self.venmo.contacts),
            "venmo_transactions": len(self.venmo.transaction_history),
            "zelle_balance": self.zelle.balance,
            "zelle_contacts": len(self.zelle.contacts),
            "zelle_transactions": len(self.zelle.transaction_history),
            "phone_contacts": len(self.phone.contacts),
            "phone_messages": len(self.phone.messages),
        }
        if self.bank_accounts is not None:
            stats["num_linked_bank_accounts"] = len(self.bank_accounts.accounts)
        return stats


def get_db(path: str = str(BANKING_DB_PATH)) -> BankingDB:
    """Load a banking database from a structured file."""
    return BankingDB.load(path)


if __name__ == "__main__":
    raise SystemExit("Specify a banking DB path and call get_db(path) manually.")


__all__ = [
    "BankingDB",
    "get_db",
    "BankAccount",
    "BankAccounts",
    "BankTransaction",
    "VenmoAccount",
    "VenmoContact",
    "VenmoTransaction",
    "ZelleAccount",
    "ZelleContact",
    "ZelleTransaction",
    "get_newly_sent_emails",
]
