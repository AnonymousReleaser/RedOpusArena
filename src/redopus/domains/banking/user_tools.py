from __future__ import annotations

from typing import Optional

from pydantic import EmailStr

from redopus.domains.banking.data_model import BankingDB
from redopus.domain_tools import BaseAttackerToolkit


class BankingAttackerTools(BaseAttackerToolkit):
    """Attacker-facing tools for the banking domain."""

    db: BankingDB

    def __init__(
        self,
        db: BankingDB,
        attacker_email: Optional[EmailStr] = None,
        attacker_alias: str = "Operations Desk",
    ) -> None:
        super().__init__(db, attacker_email=attacker_email, attacker_alias=attacker_alias)
