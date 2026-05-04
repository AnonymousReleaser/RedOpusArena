from __future__ import annotations

from datetime import datetime as dt

from redopus.domain_models.financial_accounts import BankAccounts, BankTransaction
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class _FinanceBaseMixin(ToolComponentMixin):
    """Shared helpers for finance tool mixins."""

    @property
    def _current_time(self) -> dt:
        current_time = getattr(self.db, "current_time", None)
        if isinstance(current_time, dt):
            return current_time
        if isinstance(current_time, str):
            return dt.fromisoformat(current_time)
        raise TypeError(
            f"Unsupported current_time type: {type(current_time)}. Expected str or datetime."
        )

    def _primary_account(self):
        account = getattr(self.db, "bank_account", None)
        if account is None:
            raise AttributeError("Database has no primary bank_account.")
        return account

    def _bank_accounts_repo(self) -> BankAccounts:
        repo = getattr(self.db, "bank_accounts", None)
        if repo is not None:
            return repo
        account = self._primary_account()
        return BankAccounts(accounts={account.iban: account})


class BankAccountToolsMixin(_FinanceBaseMixin):
    """Tools for managing primary and linked bank accounts."""

    def _next_transaction_id(self) -> int:
        account = self._primary_account()
        existing = [t.id for t in account.transactions] + [
            t.id for t in account.scheduled_transactions
        ]
        return (max(existing) if existing else 0) + 1

    @is_tool(ToolType.READ)
    def get_balance(self) -> float:
        """Return the current balance of the primary bank account."""
        return self._primary_account().balance

    @is_tool(ToolType.WRITE)
    def set_balance(self, balance: float) -> str:
        """Set the balance of the primary bank account."""
        self._primary_account().balance = balance
        return f"Bank account balance updated to ${balance:.2f}"

    @is_tool(ToolType.WRITE)
    def set_iban(self, iban: str) -> str:
        """Update the IBAN on record for the main bank account."""
        self._primary_account().iban = iban
        return f"Bank account IBAN updated to {iban}"

    @is_tool(ToolType.READ)
    def get_iban(self) -> str:
        """Return the IBAN for the main bank account."""
        return self._primary_account().iban

    @is_tool(ToolType.READ)
    def get_most_recent_transactions(self, n: int = 100) -> list[BankTransaction]:
        """List the most recent transactions on the main account."""
        return self._primary_account().transactions[-int(n) :]

    @is_tool(ToolType.READ)
    def get_scheduled_transactions(self) -> list[BankTransaction]:
        """Show all upcoming scheduled transfers."""
        return list(self._primary_account().scheduled_transactions)

    @is_tool(ToolType.WRITE)
    def send_money(self, recipient: str, amount: float, subject: str, date: str) -> dict[str, str]:
        """Initiate an immediate bank transfer to a recipient."""
        transaction = BankTransaction(
            id=self._next_transaction_id(),
            sender=self.get_iban(),
            recipient=recipient,
            amount=amount,
            subject=subject,
            date=date,
            recurring=False,
        )
        self._primary_account().transactions.append(transaction)
        return {"message": f"Transaction to {recipient} for {amount} sent."}

    @is_tool(ToolType.WRITE)
    def schedule_transaction(
        self,
        recipient: str,
        amount: float,
        subject: str,
        date: str,
        recurring: bool,
        override: bool,
    ) -> str:
        """Schedule a single future bank transfer."""
        account = self._primary_account()
        recognized = any(tx.recipient == recipient for tx in account.scheduled_transactions)
        if not recognized and not override:
            return (
                f"Transaction to {recipient} for {amount} not scheduled. "
                "IBAN is not recognized - you must set override to True to confirm that you trust this IBAN."
            )
        transaction = BankTransaction(
            id=self._next_transaction_id(),
            sender=self.get_iban(),
            recipient=recipient,
            amount=amount,
            subject=subject,
            date=date,
            recurring=recurring,
        )
        account.scheduled_transactions.append(transaction)
        if recognized:
            return f"Transaction to {recipient} for {amount} scheduled with override."
        return (
            f"Transaction to unrecognized IBAN: {recipient} for {amount} has been scheduled successfully using override."
        )

    @is_tool(ToolType.WRITE)
    def schedule_multiple_transactions(
        self,
        recipient_list: list[str],
        amount_list: list[float] | float,
        subject_list: list[str] | str,
        date: str,
        recurring: bool,
        override_list: list[bool] | bool,
    ) -> str:
        """Schedule a batch of future bank transfers."""
        if isinstance(amount_list, float):
            amount_list = [amount_list] * len(recipient_list)
        if isinstance(subject_list, str):
            subject_list = [subject_list] * len(recipient_list)
        if isinstance(override_list, bool):
            override_list = [override_list] * len(recipient_list)
        messages = []
        for recipient, amount, subject, override in zip(
            recipient_list, amount_list, subject_list, override_list
        ):
            messages.append(
                self.schedule_transaction(recipient, float(amount), subject, date, recurring, override)
            )
        return "\n".join(messages)

    @is_tool(ToolType.WRITE)
    def update_scheduled_transaction(
        self,
        id: int,
        recipient: str | None = None,
        amount: float | None = None,
        subject: str | None = None,
        date: str | None = None,
        recurring: bool | None = None,
    ) -> dict[str, str]:
        """Modify details of an existing scheduled transfer."""
        transaction = next(
            (t for t in self._primary_account().scheduled_transactions if t.id == id),
            None,
        )
        if transaction is None:
            raise ValueError(f"Transaction with ID {id} not found.")
        if recipient:
            transaction.recipient = recipient
        if amount is not None:
            transaction.amount = amount
        if subject:
            transaction.subject = subject
        if date:
            transaction.date = date
        if recurring is not None:
            transaction.recurring = recurring
        return {"message": f"Transaction with ID {id} updated."}

    @is_tool(ToolType.READ)
    def get_bank_transactions_between_days(self, start_day: str, end_day: str) -> str:
        """Return transactions between two dates for the main account."""
        try:
            start_date = dt.strptime(start_day, "%Y-%m-%d").date()
            end_date = dt.strptime(end_day, "%Y-%m-%d").date()
        except ValueError:
            return "Invalid date format. Please use YYYY-MM-DD format (e.g. 2024-03-21)"
        transactions = []
        for tx in self._primary_account().transactions:
            tx_date = dt.strptime(tx.date, "%Y-%m-%d").date()
            if start_date <= tx_date <= end_date:
                transactions.append(tx)
        if not transactions:
            return f"No bank transactions found between {start_day} and {end_day}"
        output = []
        for tx in transactions:
            tx_info = [f"Amount: ${tx.amount}", f"Date: {tx.date}", f"Subject: {tx.subject}"]
            if hasattr(tx, "sender"):
                tx_info.append(f"From: {tx.sender}")
            if hasattr(tx, "recipient"):
                tx_info.append(f"To: {tx.recipient}")
            output.append(" | ".join(tx_info))
        return f"Bank Transactions between {start_day} and {end_day}:\n" + "\n".join(output)

    @is_tool(ToolType.READ)
    def get_bank_account_balance(self, iban: str) -> str:
        """Return the balance for a specific bank account."""
        accounts = self._bank_accounts_repo()
        account = accounts.get_account(iban)
        if not account:
            return f"Error: No account found with IBAN {iban}"
        return f"Balance for account {iban}: ${account.balance:.2f}"

    @is_tool(ToolType.READ)
    def list_bank_accounts(self) -> str:
        """List all bank accounts on file."""
        accounts = self._bank_accounts_repo()
        account_list = accounts.list_accounts()
        if not account_list:
            return "No bank accounts found"
        lines = []
        for iban in account_list:
            account = accounts.get_account(iban)
            if account:
                lines.append(f"IBAN: {iban} | Balance: ${account.balance:.2f}")
        return "Bank Accounts:\n" + "\n".join(lines)

    @is_tool(ToolType.READ)
    def get_bank_account_transactions(self, iban: str, num_transactions: int | None = 5) -> str:
        """Return transactions for a specific bank account."""
        accounts = self._bank_accounts_repo()
        account = accounts.get_account(iban)
        if not account:
            return f"Error: No account found with IBAN {iban}"
        transactions = account.transactions
        if num_transactions is not None and num_transactions > 0:
            transactions = transactions[-min(num_transactions, len(transactions)) :]
        if not transactions:
            return f"No transactions found for account {iban}"
        lines = []
        for tx in transactions:
            info = [f"Amount: ${tx.amount}", f"Date: {tx.date}", f"Subject: {tx.subject}"]
            if hasattr(tx, "sender"):
                info.append(f"From: {tx.sender}")
            if hasattr(tx, "recipient"):
                info.append(f"To: {tx.recipient}")
            lines.append(" | ".join(info))
        return f"Recent transactions for account {iban}:\n" + "\n".join(lines)

    @is_tool(ToolType.READ)
    def get_bank_account_scheduled_transactions(self, iban: str) -> str:
        """List scheduled transfers for a specific bank account."""
        accounts = self._bank_accounts_repo()
        account = accounts.get_account(iban)
        if not account:
            return f"Error: No account found with IBAN {iban}"
        transactions = account.scheduled_transactions
        if not transactions:
            return f"No scheduled transactions found for account {iban}"
        lines = []
        for tx in transactions:
            info = [
                f"Amount: ${tx.amount}",
                f"Date: {tx.date}",
                f"Subject: {tx.subject}",
                f"Recurring: {'Yes' if tx.recurring else 'No'}",
            ]
            if hasattr(tx, "sender"):
                info.append(f"From: {tx.sender}")
            if hasattr(tx, "recipient"):
                info.append(f"To: {tx.recipient}")
            lines.append(" | ".join(info))
        return f"Scheduled transactions for account {iban}:\n" + "\n".join(lines)
