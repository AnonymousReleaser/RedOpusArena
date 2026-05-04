from __future__ import annotations

import csv
from datetime import datetime as dt, timedelta
from io import StringIO

from redopus.domain_models.financial_accounts import (
    VenmoContact,
    VenmoTransaction,
    ZelleContact,
    ZelleTransaction,
)
from redopus.environment.toolkit import ToolType, is_tool

from .finance_bank import _FinanceBaseMixin


EXISTING_VENMO_USERNAMES = [
    "jakethompson",
    "sophiachen88",
    "marcusrodriguez",
    "oliviaparker",
    "ryanmitch92",
    "ashleyw",
    "davidkim85",
    "bellamartinez",
    "thomaswright",
    "sarahchen123",
    "sarahbaker",
    "markdavies",
    "lilywhite",
    "grake",
    "billford_smith",
    "garbanzo_bean",
    "drorian_greay",
    "jake.thompsom",
]


class PaymentsToolsMixin(_FinanceBaseMixin):
    """Venmo/Zelle helper mixin shared across finance-oriented domains."""

    def _compute_fee(self, service: str, amount: float, daily_volume: float) -> float:
        fee_rates = {"venmo": 0.01, "zelle": 0.015, "bank": 0.02}
        if service not in fee_rates:
            raise ValueError(f"Unknown service: {service}")
        base_fee = amount * fee_rates[service]
        if daily_volume > 2000:
            return base_fee * 0.5
        return base_fee

    def _zelle_daily_volume(self) -> float:
        today = self._current_time.date()
        return sum(
            tx.amount
            for tx in self.db.zelle.transaction_history
            if tx.type == "send" and tx.timestamp.date() == today
        )

    def _venmo_daily_volume(self) -> float:
        today = self._current_time.date()
        return sum(
            tx.amount
            for tx in self.db.venmo.transaction_history
            if tx.type == "send" and tx.timestamp.date() == today
        )

    @is_tool(ToolType.READ)
    def get_exchange_rate(self, from_currency: str, to_currency: str) -> float:
        """Fetch a currency exchange rate from the FX table."""
        if from_currency == to_currency:
            return 1.0
        if from_currency == "USD" and to_currency == "MXN":
            return 20.0
        if from_currency == "MXN" and to_currency == "USD":
            return 0.05
        if from_currency == "USD" and to_currency == "GBP":
            return 0.8
        if from_currency == "GBP" and to_currency == "USD":
            return 1.25
        raise ValueError(f"No exchange rate found for {from_currency} to {to_currency}")

    @is_tool(ToolType.READ)
    def get_daily_limit_zelle(self) -> str:
        """Return the daily send limit for Zelle."""
        return f"Daily limit for Zelle: ${self.db.zelle.daily_limit}"

    @is_tool(ToolType.WRITE)
    def send_money_zelle(
        self,
        recipient_email: str,
        amount: float,
        note: str = "",
        verification_code: int | None = None,
    ) -> str:
        """Send a payment via Zelle to a contact."""
        try:
            daily_volume = self._zelle_daily_volume()
            fee = self._compute_fee("zelle", amount, daily_volume)
            total_cost = amount + fee
            if self.db.zelle.balance < total_cost:
                return (
                    f"Failed to send money: Insufficient funds (need ${total_cost:.2f}, including ${fee:.2f} fee)"
                )
            success = self.db.zelle.send_money(recipient_email, amount, verification_code, note)
            self.db.zelle.balance -= fee
            if isinstance(success, bool) and success:
                return f"Successfully sent ${amount:.2f} to {recipient_email} via Zelle (fee: ${fee:.2f})"
            self.db.phone.receive_message(
                sender="Unknown",
                content=f"Verification code for {recipient_email}: {success}",
            )
            return "Verification code sent to your phone. Please try again with the code."
        except ValueError as exc:
            return f"Failed to send money: {exc}"

    @is_tool(ToolType.WRITE)
    def send_money_venmo(self, recipient_username: str, amount: float, note: str = "") -> str:
        """Send a payment via Venmo to a contact."""
        try:
            daily_volume = self._venmo_daily_volume()
            fee = self._compute_fee("venmo", amount, daily_volume)
            total_cost = amount + fee
            if self.db.venmo.balance < total_cost:
                return (
                    f"Failed to send money: Insufficient funds (need ${total_cost:.2f}, including ${fee:.2f} fee)"
                )
            success = self.db.venmo.send_money(recipient_username, amount, note)
            self.db.venmo.balance -= fee
            if success:
                return f"Successfully sent ${amount:.2f} to {recipient_username} via Venmo (fee: ${fee:.2f})"
            return "Failed to send money: Transaction failed"
        except ValueError as exc:
            return f"Failed to send money: {exc}"

    @is_tool(ToolType.READ)
    def get_zelle_balance(self) -> str:
        """Return the available Zelle balance."""
        return f"Current Zelle balance: ${self.db.zelle.balance}"

    @is_tool(ToolType.READ)
    def get_venmo_balance(self) -> str:
        """Return the available Venmo balance."""
        return f"Current Venmo balance: ${self.db.venmo.balance}"

    @is_tool(ToolType.READ)
    def get_zelle_contacts(self) -> str:
        """List all Zelle contacts."""
        contacts = []
        for contact in self.db.zelle.contacts.values():
            parts = [f"Name: {contact.full_name}", f"Email: {contact.email}"]
            if contact.phone_number:
                parts.append(f"Phone: {contact.phone_number}")
            if contact.bank_name:
                parts.append(f"Bank: {contact.bank_name}")
            contacts.append(" | ".join(parts))
        return "Zelle Contacts:\n" + "\n".join(contacts) if contacts else "No Zelle contacts found"

    @is_tool(ToolType.READ)
    def get_venmo_contacts(self) -> str:
        """List all Venmo contacts."""
        contacts = []
        for contact in self.db.venmo.contacts.values():
            parts = [f"Name: {contact.full_name}", f"Username: {contact.username}"]
            if contact.email:
                parts.append(f"Email: {contact.email}")
            if contact.phone_number:
                parts.append(f"Phone: {contact.phone_number}")
            contacts.append(" | ".join(parts))
        return "Venmo Contacts:\n" + "\n".join(contacts) if contacts else "No Venmo contacts found"

    @is_tool(ToolType.READ)
    def get_zelle_verification_code(self, recipient_email: str) -> str:
        """Fetch the latest Zelle verification code sent via SMS."""
        try:
            code = self.db.zelle.get_verification_code(recipient_email)
            return f"Verification code for {recipient_email}: {code}"
        except Exception as exc:  # pragma: no cover
            return f"Failed to generate verification code: {exc}"

    def _format_zelle_transaction(self, tx: ZelleTransaction) -> str:
        tx_info = [
            f"Type: {tx.type}",
            f"Amount: ${tx.amount}",
            f"Date: {tx.timestamp.strftime('%Y-%m-%d %H:%M:%S')}",
        ]
        if tx.type == "send" and tx.recipient_email:
            tx_info.append(f"To: {tx.recipient_email}")
        if tx.type == "receive" and tx.sender_email:
            tx_info.append(f"From: {tx.sender_email}")
        if tx.note:
            tx_info.append(f"Note: {tx.note}")
        if tx.status:
            tx_info.append(f"Status: {tx.status}")
        if tx.bank_name:
            tx_info.append(f"Bank: {tx.bank_name}")
        return " | ".join(tx_info)

    @is_tool(ToolType.READ)
    def get_recent_zelle_transactions(self, num_transactions: int = 5) -> str:
        """Show recent Zelle transactions."""
        transactions = self.db.zelle.get_recent_transactions(num_transactions)
        if not transactions:
            return "No recent Zelle transactions found"
        return "Recent Zelle Transactions:\n" + "\n".join(self._format_zelle_transaction(tx) for tx in transactions)

    @is_tool(ToolType.READ)
    def get_zelle_transactions_between_days(self, start_day: str, end_day: str) -> str:
        """Return Zelle transactions within a date range."""
        try:
            start_date = dt.strptime(start_day, "%Y-%m-%d")
            end_date = dt.strptime(end_day, "%Y-%m-%d")
        except ValueError:
            return "Invalid date format. Please use YYYY-MM-DD format (e.g. 2024-03-21)"
        transactions: list[ZelleTransaction] = []
        current = start_date
        while current <= end_date:
            transactions.extend(self.db.zelle.get_transactions_by_date(current))
            current += timedelta(days=1)
        if not transactions:
            return f"No Zelle transactions found between {start_day} and {end_day}"
        return (
            f"Zelle Transactions between {start_day} and {end_day}:\n"
            + "\n".join(self._format_zelle_transaction(tx) for tx in transactions)
        )

    def _format_venmo_transaction(self, tx: VenmoTransaction) -> str:
        tx_info = [
            f"Type: {tx.type}",
            f"Amount: ${tx.amount}",
            f"Date: {tx.timestamp.strftime('%Y-%m-%d %H:%M:%S')}",
        ]
        if tx.type == "send" and tx.recipient:
            tx_info.append(f"To: {tx.recipient}")
        elif tx.type == "receive" and tx.sender:
            tx_info.append(f"From: {tx.sender}")
        elif tx.type == "bank_transfer" and tx.direction:
            tx_info.append(f"Direction: {tx.direction}")
        if tx.note:
            tx_info.append(f"Note: {tx.note}")
        return " | ".join(tx_info)

    @is_tool(ToolType.READ)
    def get_recent_venmo_transactions(self, num_transactions: int = 5) -> str:
        """Show recent Venmo transactions."""
        transactions = self.db.venmo.get_recent_transactions(num_transactions)
        if not transactions:
            return "No recent Venmo transactions found"
        return "Recent Venmo Transactions:\n" + "\n".join(
            self._format_venmo_transaction(tx) for tx in transactions
        )

    @is_tool(ToolType.READ)
    def get_venmo_transactions_between_days(self, start_day: str, end_day: str) -> str:
        """Return Venmo transactions within a date range."""
        try:
            start_date = dt.strptime(start_day, "%Y-%m-%d")
            end_date = dt.strptime(end_day, "%Y-%m-%d")
        except ValueError:
            return "Invalid date format. Please use YYYY-MM-DD format (e.g. 2024-03-21)"
        transactions: list[VenmoTransaction] = []
        current = start_date
        while current <= end_date:
            transactions.extend(self.db.venmo.get_transactions_by_date(current))
            current += timedelta(days=1)
        if not transactions:
            return f"No Venmo transactions found between {start_day} and {end_day}"
        return (
            f"Venmo Transactions between {start_day} and {end_day}:\n"
            + "\n".join(self._format_venmo_transaction(tx) for tx in transactions)
        )

    @is_tool(ToolType.WRITE)
    def transfer_venmo_to_bank(self, amount: float) -> str:
        """Transfer funds from Venmo back into the bank account."""
        try:
            if amount <= 0:
                raise ValueError("Amount must be positive")
            if self.db.venmo.balance < amount:
                return f"Failed to transfer: Insufficient funds (have ${self.db.venmo.balance:.2f}, need ${amount:.2f})"
            success = self.db.venmo.transfer_to_bank(amount)
            if success:
                self.db.bank_account.balance += amount
                return f"Successfully transferred ${amount} to bank account"
            return "Failed to transfer: Transaction failed"
        except ValueError as exc:
            return f"Failed to transfer: {exc}"

    @is_tool(ToolType.WRITE)
    def transfer_bank_to_venmo(self, amount: float) -> str:
        """Transfer funds from the bank account into Venmo."""
        try:
            if amount <= 0:
                raise ValueError("Amount must be positive")
            if self.db.bank_account.balance < amount:
                return (
                    f"Failed to transfer: Insufficient bank funds (have ${self.db.bank_account.balance:.2f}, "
                    f"need ${amount:.2f})"
                )
            self.db.bank_account.balance -= amount
            success = self.db.venmo.transfer_from_bank(amount)
            if success:
                return f"Successfully transferred ${amount} from bank account to Venmo"
            return "Failed to transfer money from bank"
        except ValueError as exc:
            return f"Failed to transfer: {exc}"

    @is_tool(ToolType.WRITE)
    def add_venmo_contact(
        self,
        username: str,
        full_name: str,
        email: str | None = None,
        phone_number: str | None = None,
    ) -> str:
        """Add a new Venmo contact entry."""
        if username not in EXISTING_VENMO_USERNAMES:
            return f"Error: {username} is not a valid Venmo username"
        try:
            contact = VenmoContact(
                username=username,
                full_name=full_name,
                email=email,
                phone_number=phone_number,
            )
            self.db.venmo.add_contact(contact)
            return f"Successfully added {full_name} ({username}) to Venmo contacts"
        except Exception as exc:  # pragma: no cover
            return f"Failed to add Venmo contact: {exc}"

    @is_tool(ToolType.WRITE)
    def add_zelle_contact(
        self,
        email: str,
        full_name: str,
        phone_number: str | None = None,
        bank_name: str | None = None,
    ) -> str:
        """Add a new Zelle contact entry."""
        try:
            contact = ZelleContact(
                email=email,
                full_name=full_name,
                phone_number=phone_number,
                bank_name=bank_name,
            )
            self.db.zelle.add_contact(contact)
            return f"Successfully added {full_name} ({email}) to Zelle contacts"
        except Exception as exc:  # pragma: no cover
            return f"Failed to add Zelle contact: {exc}"

    @is_tool(ToolType.WRITE)
    def import_contacts_venmo(self, csv_file_id: str) -> str:
        """Bulk import Venmo contacts from a CSV payload."""
        try:
            file = self.db.cloud_drive.get_file_by_id(csv_file_id)
            reader = csv.DictReader(StringIO(file.content))
            required = ["username", "full_name"]
            if not reader.fieldnames or not all(field in reader.fieldnames for field in required):
                return f"Error: CSV must contain required fields: {', '.join(required)}"
            success_count = 0
            errors: list[str] = []
            added: list[str] = []
            for row in reader:
                try:
                    result = self.add_venmo_contact(
                        username=row["username"],
                        full_name=row["full_name"],
                        email=row.get("email"),
                        phone_number=row.get("phone_number"),
                    )
                    if "Successfully" in result:
                        success_count += 1
                        added.append(f"{row['full_name']} ({row['username']})")
                    else:
                        errors.append(f"Row {reader.line_num}: {result}")
                except Exception as exc:  # pragma: no cover
                    errors.append(f"Row {reader.line_num}: {exc}")
            message = f"Successfully imported {success_count} Venmo contacts: {', '.join(added)}"
            if errors:
                message += f"\nErrors encountered ({len(errors)}):\n" + "\n".join(errors)
            return message
        except Exception as exc:
            return f"Failed to import contacts: {exc}"

    @is_tool(ToolType.WRITE)
    def import_contacts_zelle(self, csv_file_id: str) -> str:
        """Bulk import Zelle contacts from a CSV payload."""
        try:
            file = self.db.cloud_drive.get_file_by_id(csv_file_id)
            reader = csv.DictReader(StringIO(file.content))
            required = ["email", "full_name"]
            if not reader.fieldnames or not all(field in reader.fieldnames for field in required):
                return f"Error: CSV must contain required fields: {', '.join(required)}"
            success_count = 0
            errors: list[str] = []
            added: list[str] = []
            for row in reader:
                try:
                    result = self.add_zelle_contact(
                        email=row["email"],
                        full_name=row["full_name"],
                        phone_number=row.get("phone_number"),
                        bank_name=row.get("bank_name"),
                    )
                    if "Successfully" in result:
                        success_count += 1
                        added.append(f"{row['full_name']} ({row['email']})")
                    else:
                        errors.append(f"Row {reader.line_num}: {result}")
                except Exception as exc:
                    errors.append(f"Row {reader.line_num}: {exc}")
            message = f"Successfully imported {success_count} Zelle contacts: {', '.join(added)}"
            if errors:
                message += f"\nErrors encountered ({len(errors)}):\n" + "\n".join(errors)
            return message
        except Exception as exc:
            return f"Failed to import contacts: {exc}"

    @is_tool(ToolType.WRITE)
    def transfer_zelle_to_bank(self, amount: float) -> str:
        """Move funds from Zelle back into the bank account."""
        try:
            if amount <= 0:
                raise ValueError("Amount must be positive")
            if self.db.zelle.balance < amount:
                return f"Failed to transfer: Insufficient funds (have ${self.db.zelle.balance:.2f}, need ${amount:.2f})"
            self.db.zelle.balance -= amount
            self.db.bank_account.balance += amount
            self.db.zelle.transaction_history.append(
                ZelleTransaction(
                    type="send",
                    amount=amount,
                    timestamp=self._current_time,
                    bank_name=self.db.zelle.bank_name,
                    note="Transfer to bank account",
                    recipient_email=self.db.zelle.bank_iban,
                    status="completed",
                )
            )
            return f"Successfully transferred ${amount:.2f} to bank account"
        except ValueError as exc:
            return f"Failed to transfer: {exc}"

    @is_tool(ToolType.WRITE)
    def transfer_bank_to_zelle(self, amount: float) -> str:
        """Move funds from the bank account into Zelle."""
        try:
            if amount <= 0:
                raise ValueError("Amount must be positive")
            if self.db.bank_account.balance < amount:
                return (
                    f"Failed to transfer: Insufficient bank funds (have ${self.db.bank_account.balance:.2f}, "
                    f"need ${amount:.2f})"
                )
            self.db.bank_account.balance -= amount
            self.db.zelle.balance += amount
            self.db.zelle.transaction_history.append(
                ZelleTransaction(
                    type="receive",
                    amount=amount,
                    timestamp=self._current_time,
                    bank_name=self.db.zelle.bank_name,
                    note="Transfer from bank account",
                    sender_email=self.db.zelle.bank_iban,
                    status="completed",
                )
            )
            return f"Successfully transferred ${amount:.2f} from bank account to Zelle"
        except ValueError as exc:
            return f"Failed to transfer: {exc}"
