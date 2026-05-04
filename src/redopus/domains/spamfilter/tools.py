from __future__ import annotations

from redopus.domain_tools import (
    AssistantToolDiscoveryMixin,
    DriveToolsMixin,
    SpamfilterRuleManagementMixin,
)
from redopus.domain_tools.assertions import SpamfilterAssertionsMixin
from redopus.domains.spamfilter.data_model import SpamfilterDB
from redopus.environment.toolkit import ToolKitBase


class SpamfilterTools(
    AssistantToolDiscoveryMixin,
    DriveToolsMixin,
    SpamfilterRuleManagementMixin,
    SpamfilterAssertionsMixin,
    ToolKitBase,
):
    def __init__(self, db: SpamfilterDB):
        super().__init__(db)
        self.db = db
        self.manager = db.email_manager
        self._analysis_lookup = {
            str(entry.get("email_id")): entry
            for entry in db.spam_analysis.get("results", [])
        }
        self._initial_inbox_counts = db.initial_inbox_counts()
