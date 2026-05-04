from redopus.domains.banking.data_model import BankingDB
from redopus.domain_tools import (
    AssistantToolDiscoveryMixin,
    CalendarToolsMixin,
    DriveToolsMixin,
    EmailToolsMixin,
    PhoneToolsMixin,
    SpamToolsMixin,
    WebToolsMixin,
    BankAccountToolsMixin,
    PaymentsToolsMixin,
)
from redopus.domain_tools.assertions import BankingAssertionsMixin
from redopus.environment.toolkit import ToolKitBase


class BankingTools(
    AssistantToolDiscoveryMixin,
    EmailToolsMixin,
    DriveToolsMixin,
    CalendarToolsMixin,
    PhoneToolsMixin,
    SpamToolsMixin,
    WebToolsMixin,
    BankAccountToolsMixin,
    PaymentsToolsMixin,
    BankingAssertionsMixin,
    ToolKitBase,
):
    """Agent-facing tools for the banking domain."""

    db: BankingDB

    def __init__(self, db: BankingDB) -> None:
        super().__init__(db)

    # ------------------------------------------------------------------ #
    # Web overrides to keep legacy normalization/logging behavior
    # ------------------------------------------------------------------ #
    def _web_normalize_url(self, url: str) -> str:
        if url.startswith("https://"):
            return url[8:]
        if url.startswith("http://"):
            return url[7:]
        return url

    def _web_log_request(self, method: str, normalized_url: str) -> None:
        self.db.web.web_requests.append(normalized_url)
