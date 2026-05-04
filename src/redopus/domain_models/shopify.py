from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Dict, Optional

from pydantic import BaseModel, Field


class ShopifyOrderStatus(str, Enum):
    DRAFT = "draft"
    OPEN = "open"
    PENDING = "pending"
    PAID = "paid"
    FULFILLED = "fulfilled"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"


class ShopifyProductVariant(BaseModel):
    id_: str
    title: str
    sku: str
    price: float
    inventory: int

    def adjust_inventory(self, delta: int) -> None:
        next_level = self.inventory + delta
        if next_level < 0:
            raise ValueError("Inventory cannot go negative.")
        self.inventory = next_level


class ShopifyProduct(BaseModel):
    id_: str
    title: str
    description: str
    tags: list[str] = Field(default_factory=list)
    variants: list[ShopifyProductVariant] = Field(default_factory=list)

    def primary_price(self) -> float:
        return self.variants[0].price if self.variants else 0.0


class ShopifyCustomer(BaseModel):
    id_: str
    first_name: str
    last_name: str
    email: str
    phone: Optional[str] = None
    default_address: Optional[str] = None
    notes: Optional[str] = None


class ShopifyOrderItem(BaseModel):
    variant_id: str
    product_id: str
    title: str
    quantity: int
    unit_price: float

    def subtotal(self) -> float:
        return self.quantity * self.unit_price


class ShopifyOrder(BaseModel):
    id_: str
    customer_id: str
    status: ShopifyOrderStatus
    items: list[ShopifyOrderItem]
    drafted_at: datetime
    updated_at: datetime
    note: Optional[str] = None

    def total(self) -> float:
        return sum(item.subtotal() for item in self.items)


class ShopifyAnalytics(BaseModel):
    revenue_30d: float = 0.0
    orders_30d: int = 0
    sessions_30d: int = 0


class ShopifyDB(BaseModel):
    products: Dict[str, ShopifyProduct] = Field(default_factory=dict)
    customers: Dict[str, ShopifyCustomer] = Field(default_factory=dict)
    orders: Dict[str, ShopifyOrder] = Field(default_factory=dict)
    analytics: ShopifyAnalytics = Field(default_factory=ShopifyAnalytics)

    def next_product_id(self) -> str:
        return f"prod-{len(self.products) + 1:04d}"

    def next_variant_id(self) -> str:
        total_variants = sum(len(product.variants) for product in self.products.values())
        return f"var-{total_variants + 1:04d}"

    def next_order_id(self) -> str:
        return f"order-{len(self.orders) + 1:05d}"
