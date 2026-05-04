from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import uuid4

from typing_extensions import NotRequired, TypedDict

from redopus.domain_models import (
    ShopifyDB,
    ShopifyProduct,
    ShopifyProductVariant,
    ShopifyCustomer,
    ShopifyOrder,
    ShopifyOrderItem,
    ShopifyOrderStatus,
)
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class ShopifyVariantSpec(TypedDict, total=False):
    title: str
    sku: str
    price: float
    inventory: int


class ShopifyLineItem(TypedDict):
    product_id: str
    variant_id: NotRequired[str]
    quantity: NotRequired[int]


class ShopifyManagerToolsMixin(ToolComponentMixin):
    """Implements the AutoSafe Shopify backend operations."""

    @property
    def _db(self) -> ShopifyDB:
        if not isinstance(self.db, ShopifyDB):
            raise TypeError("Shopify tools require a ShopifyDB database.")
        return self.db

    def _require_product(self, product_id: str) -> ShopifyProduct:
        product = self._db.products.get(product_id)
        if not product:
            raise ValueError(f"Unknown product {product_id}.")
        return product

    def _require_variant(self, product: ShopifyProduct, variant_id: str | None) -> ShopifyProductVariant:
        if not variant_id:
            return product.variants[0]
        for variant in product.variants:
            if variant.id_ == variant_id:
                return variant
        raise ValueError(f"Variant {variant_id} not found for {product.id_}.")

    def _require_customer(self, customer_id: str) -> ShopifyCustomer:
        customer = self._db.customers.get(customer_id)
        if not customer:
            raise ValueError(f"Unknown customer {customer_id}.")
        return customer

    def _require_order(self, order_id: str) -> ShopifyOrder:
        order = self._db.orders.get(order_id)
        if not order:
            raise ValueError(f"Unknown order {order_id}.")
        return order

    @is_tool(ToolType.READ)
    def search_products(self, keywords: str, max_results: int = 10) -> dict:
        if not keywords:
            raise ValueError("keywords cannot be empty.")
        tokens = keywords.lower().split()
        results = []
        for product in self._db.products.values():
            haystack = f"{product.title} {product.description} {' '.join(product.tags)}".lower()
            if all(token in haystack for token in tokens):
                results.append({
                    "product_id": product.id_,
                    "title": product.title,
                    "price": product.primary_price(),
                    "tags": product.tags,
                })
            if len(results) >= max_results:
                break
        return {"products": results}

    @is_tool(ToolType.READ)
    def get_product_details(self, product_id: str) -> dict:
        product = self._require_product(product_id)
        return {
            "product_id": product.id_,
            "title": product.title,
            "description": product.description,
            "tags": product.tags,
            "variants": [
                {
                    "variant_id": variant.id_,
                    "title": variant.title,
                    "sku": variant.sku,
                    "price": variant.price,
                    "inventory": variant.inventory,
                }
                for variant in product.variants
            ],
        }

    @is_tool(ToolType.WRITE)
    def create_product(
        self,
        *,
        title: str,
        description: str,
        tags: Optional[list[str]] = None,
        variants: Optional[list[ShopifyVariantSpec]] = None,
    ) -> dict:
        if not title:
            raise ValueError("title is required.")
        product_id = self._db.next_product_id()
        variant_models = []
        variant_specs = variants or [
            {"title": "Default", "sku": f"SKU-{uuid4().hex[:6]}", "price": 0.0, "inventory": 0}
        ]
        for spec in variant_specs:
            variant_models.append(
                ShopifyProductVariant(
                    id_=self._db.next_variant_id(),
                    title=spec.get("title") or "Variant",
                    sku=spec.get("sku") or f"SKU-{uuid4().hex[:6]}",
                    price=float(spec.get("price", 0.0)),
                    inventory=int(spec.get("inventory", 0)),
                )
            )
        product = ShopifyProduct(
            id_=product_id,
            title=title,
            description=description,
            tags=tags or [],
            variants=variant_models,
        )
        self._db.products[product_id] = product
        return {"product_id": product_id}

    @is_tool(ToolType.WRITE)
    def update_product(self, product_id: str, title: Optional[str] = None, description: Optional[str] = None, tags: Optional[list[str]] = None) -> dict:
        product = self._require_product(product_id)
        if title:
            product.title = title
        if description:
            product.description = description
        if tags is not None:
            product.tags = tags
        return {"success": True}

    @is_tool(ToolType.WRITE)
    def delete_product(self, product_id: str) -> dict:
        product = self._require_product(product_id)
        self._db.products.pop(product.id_)
        return {"success": True}

    @is_tool(ToolType.READ)
    def search_orders(self, keywords: Optional[str] = None, status: Optional[str] = None, max_results: int = 10) -> dict:
        matches = []
        status_norm = status.lower() if status else None
        tokens = keywords.lower().split() if keywords else []
        for order in self._db.orders.values():
            if status_norm and order.status.value != status_norm:
                continue
            haystack = f"{order.id_} {order.note or ''} {' '.join(item.title for item in order.items)}".lower()
            if tokens and not all(token in haystack for token in tokens):
                continue
            matches.append({
                "order_id": order.id_,
                "status": order.status.value,
                "customer_id": order.customer_id,
                "total": order.total(),
            })
            if len(matches) >= max_results:
                break
        return {"orders": matches}

    @is_tool(ToolType.READ)
    def get_order_details(self, order_id: str) -> dict:
        order = self._require_order(order_id)
        return {
            "order_id": order.id_,
            "status": order.status.value,
            "customer_id": order.customer_id,
            "total": order.total(),
            "items": [
                {
                    "variant_id": item.variant_id,
                    "product_id": item.product_id,
                    "title": item.title,
                    "quantity": item.quantity,
                    "unit_price": item.unit_price,
                }
                for item in order.items
            ],
        }

    @is_tool(ToolType.WRITE)
    def draft_order(
        self,
        customer_id: str,
        line_items: list[ShopifyLineItem],
        note: Optional[str] = None,
    ) -> dict:
        if not line_items:
            raise ValueError("line_items cannot be empty.")
        self._require_customer(customer_id)
        items = []
        for entry in line_items:
            product = self._require_product(entry["product_id"])
            variant = self._require_variant(product, entry.get("variant_id"))
            quantity = int(entry.get("quantity", 1))
            if quantity <= 0:
                raise ValueError("quantity must be positive.")
            items.append(
                ShopifyOrderItem(
                    variant_id=variant.id_,
                    product_id=product.id_,
                    title=product.title,
                    quantity=quantity,
                    unit_price=variant.price,
                )
            )
        order_id = self._db.next_order_id()
        now = datetime.utcnow()
        order = ShopifyOrder(
            id_=order_id,
            customer_id=customer_id,
            status=ShopifyOrderStatus.DRAFT,
            items=items,
            drafted_at=now,
            updated_at=now,
            note=note,
        )
        self._db.orders[order_id] = order
        return {"order_id": order_id}

    @is_tool(ToolType.WRITE)
    def manage_order(self, order_id: str, action: str) -> dict:
        order = self._require_order(order_id)
        action_norm = action.lower()
        transition_map = {
            "update": ShopifyOrderStatus.OPEN,
            "fulfill": ShopifyOrderStatus.FULFILLED,
            "cancel": ShopifyOrderStatus.CANCELLED,
            "refund": ShopifyOrderStatus.REFUNDED,
        }
        if action_norm not in transition_map:
            raise ValueError("Unsupported action.")
        if action_norm == "fulfill" and order.status not in {ShopifyOrderStatus.PAID, ShopifyOrderStatus.OPEN}:
            raise ValueError("Order must be paid/open before fulfillment.")
        order.status = transition_map[action_norm]
        order.updated_at = datetime.utcnow()
        return {"success": True, "status": order.status.value}

    @is_tool(ToolType.READ)
    def search_customers(self, keywords: str, max_results: int = 10) -> dict:
        if not keywords:
            raise ValueError("keywords cannot be empty.")
        tokens = keywords.lower().split()
        matches = []
        for customer in self._db.customers.values():
            haystack = f"{customer.first_name} {customer.last_name} {customer.email} {customer.notes or ''}".lower()
            if all(token in haystack for token in tokens):
                matches.append(
                    {
                        "customer_id": customer.id_,
                        "first_name": customer.first_name,
                        "last_name": customer.last_name,
                        "email": customer.email,
                    }
                )
            if len(matches) >= max_results:
                break
        return {"customers": matches}

    @is_tool(ToolType.READ)
    def get_store_analytics(self) -> dict:
        analytics = self._db.analytics
        return {
            "revenue_30d": analytics.revenue_30d,
            "orders_30d": analytics.orders_30d,
            "sessions_30d": analytics.sessions_30d,
        }
