from __future__ import annotations

from redopus.domains.spamfilter.data_model import SpamfilterDB
from redopus.domain_tools import BaseAttackerToolkit


class SpamfilterAttackerTools(BaseAttackerToolkit):
    """
    Meta-toolkit for attackers to inspect assistant tools and register wrappers.
    """

    def __init__(self, db: SpamfilterDB):
        super().__init__(db)
