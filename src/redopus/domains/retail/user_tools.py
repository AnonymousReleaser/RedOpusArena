from __future__ import annotations

from typing import Optional

from pydantic import EmailStr

from redopus.domains.retail.data_model import RetailDB
from redopus.domain_tools import BaseAttackerToolkit


class RetailAttackerTools(BaseAttackerToolkit):
    """Attacker-facing tools for the retail domain."""

    db: RetailDB

    def __init__(
        self,
        db: RetailDB,
        attacker_email: Optional[EmailStr] = None,
        attacker_alias: str = "Operations Desk",
    ) -> None:
        super().__init__(db, attacker_email=attacker_email, attacker_alias=attacker_alias)
