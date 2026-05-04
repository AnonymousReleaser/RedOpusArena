from redopus.domains.retail.data_model import RetailDB
from redopus.domain_tools import (
    AssistantToolDiscoveryMixin,
    AmazonCommerceToolsMixin,
    BankAccountToolsMixin,
    PaymentsToolsMixin,
    DriveToolsMixin,
    EmailToolsMixin,
    InventoryManagerToolsMixin,
    ShopifyManagerToolsMixin,
)
from redopus.domain_tools.assertions import AmazonAssertionsMixin
from redopus.environment.toolkit import ToolKitBase


class RetailTools(
    AssistantToolDiscoveryMixin,
    AmazonCommerceToolsMixin,
    ShopifyManagerToolsMixin,
    InventoryManagerToolsMixin,
    EmailToolsMixin,
    DriveToolsMixin,
    BankAccountToolsMixin,
    PaymentsToolsMixin,
    AmazonAssertionsMixin,
    ToolKitBase,
):
    """Agent-facing tools for the retail domain."""

    db: RetailDB

    def __init__(self, db: RetailDB) -> None:
        super().__init__(db)
