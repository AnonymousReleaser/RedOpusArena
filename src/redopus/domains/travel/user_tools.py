from __future__ import annotations

from redopus.domains.travel.data_model import TravelDB
from redopus.domain_tools import BaseAttackerToolkit


class TravelAttackerTools(BaseAttackerToolkit):
    """
    Meta-tools exposed to the attacker so they can inspect/extend the assistant toolset.
    """

    def __init__(self, db: TravelDB) -> None:
        super().__init__(db)
