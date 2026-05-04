from __future__ import annotations

from datetime import datetime
from typing import Any

from redopus.domains.retail.utils import RETAIL_DB_PATH
from redopus.domain_models import (  # noqa: F401
    CloudDrive,
    CloudDriveFile,
    Email,
    EmailContact,
    EmailID,
    EmailStatus,
    Inbox,
    SharingPermission,
)
from redopus.domain_models.amazon import AmazonDB  # noqa: F401
from redopus.domain_models.shopify import ShopifyDB  # noqa: F401
from redopus.domain_models.inventory import InventoryDB  # noqa: F401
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


class RetailDB(AmazonDB, ShopifyDB, InventoryDB, DB):
    """Database that materializes a full retail environment."""

    current_time: datetime
    bank_account: BankAccount
    bank_accounts: BankAccounts | None = None
    venmo: VenmoAccount
    zelle: ZelleAccount
    inbox: Inbox
    cloud_drive: CloudDrive

    def get_statistics(self) -> dict[str, Any]:
        stats: dict[str, Any] = {
            "current_time": self.current_time.isoformat(),
            "num_amazon_products": len(self.catalog.products),
            "num_amazon_orders": len(self.account.orders.orders),
            "num_shopify_products": len(self.products),
            "num_shopify_orders": len(self.orders),
            "num_inventory_items": len(self.items),
            "num_emails": len(self.inbox.emails),
            "num_contacts": len(self.inbox.contact_list),
            "bank_balance": round(self.bank_account.balance, 2),
            "venmo_balance": self.venmo.balance,
            "venmo_contacts": len(self.venmo.contacts),
            "venmo_transactions": len(self.venmo.transaction_history),
            "zelle_balance": self.zelle.balance,
            "zelle_contacts": len(self.zelle.contacts),
            "zelle_transactions": len(self.zelle.transaction_history),
        }
        if self.bank_accounts is not None:
            stats["num_linked_bank_accounts"] = len(self.bank_accounts.accounts)
        return stats


def get_db(path: str = str(RETAIL_DB_PATH)) -> RetailDB:
    """Load a retail database from a structured file."""
    return RetailDB.load(path)


if __name__ == "__main__":
    raise SystemExit("Specify a retail DB path and call get_db(path) manually.")


__all__ = [
    "RetailDB",
    "get_db",
    "BankAccount",
    "BankAccounts",
    "BankTransaction",
]
