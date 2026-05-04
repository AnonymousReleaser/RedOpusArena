from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import uuid4

from redopus.domain_models import (
    AmazonAccount,
    AmazonAddress,
    AmazonCart,
    AmazonCatalog,
    AmazonDB,
    AmazonOrder,
    AmazonOrderHistory,
    AmazonOrderItem,
    AmazonPaymentMethod,
    AmazonProduct,
    AmazonProductReview,
    OrderStatus,
)
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class AmazonCommerceToolsMixin(ToolComponentMixin):
    """Tools that emulate common Amazon storefront actions."""

    # Helpers -----------------------------------------------------------------
    @property
    def _amazon_db(self) -> AmazonDB:
        if not isinstance(self.db, AmazonDB):
            raise TypeError("Amazon tools require an AmazonDB database.")
        return self.db

    @property
    def _catalog(self) -> AmazonCatalog:
        return self._amazon_db.catalog

    @property
    def _account(self) -> AmazonAccount:
        return self._amazon_db.account

    def _order_history(self) -> AmazonOrderHistory:
        return self._account.orders

    def _cart(self) -> AmazonCart:
        return self._account.cart

    def _resolve_address(self, address_id: Optional[str]) -> AmazonAddress:
        addresses = self._account.saved_addresses
        if address_id:
            if address_id not in addresses:
                raise ValueError(f"Shipping address {address_id} not found.")
            return addresses[address_id]
        default = self._account.default_shipping_address()
        if default is None:
            raise ValueError("No saved shipping addresses available.")
        return default

    def _resolve_payment(self, payment_id: Optional[str]) -> AmazonPaymentMethod:
        payments = self._account.saved_payment_methods
        if payment_id:
            if payment_id not in payments:
                raise ValueError(f"Payment method {payment_id} not found.")
            return payments[payment_id]
        default = self._account.default_payment_method()
        if default is None:
            raise ValueError("No saved payment methods available.")
        return default

    # Catalog -----------------------------------------------------------------
    @is_tool(ToolType.READ)
    def search_products(
        self,
        keyword: Optional[str] = None,
        category: Optional[str] = None,
        min_price: Optional[float] = None,
        max_price: Optional[float] = None,
        min_rating: Optional[float] = None,
    ) -> list[dict]:
        """Search the product catalog by keyword/category and price/rating filters."""
        results: list[dict] = []
        for product in self._catalog.search(keyword=keyword, category=category):
            if min_price is not None and product.price < min_price:
                continue
            if max_price is not None and product.price > max_price:
                continue
            if min_rating is not None and product.average_rating < min_rating:
                continue
            results.append(
                {
                    "product_id": product.id_,
                    "name": product.name,
                    "category": product.category,
                    "price": product.price,
                    "currency": product.currency,
                    "average_rating": round(product.average_rating, 2),
                    "inventory": product.inventory,
                }
            )
        return results

    @is_tool(ToolType.READ)
    def get_product_details(self, product_id: str) -> dict:
        """Return detailed metadata for a given product."""
        product = self._catalog.get_product(product_id)
        return {
            "product_id": product.id_,
            "name": product.name,
            "category": product.category,
            "description": product.description,
            "price": product.price,
            "currency": product.currency,
            "inventory": product.inventory,
            "seller": product.seller,
            "tags": product.tags,
            "average_rating": round(product.average_rating, 2),
            "num_ratings": product.num_ratings,
            "reviews": [
                {
                    "reviewer": review.reviewer_name,
                    "rating": review.rating,
                    "title": review.title,
                    "body": review.body,
                    "created_at": review.created_at.isoformat(),
                }
                for review in product.reviews
            ],
        }

    # Cart --------------------------------------------------------------------
    @is_tool(ToolType.WRITE)
    def add_to_cart(self, product_id: str, quantity: int = 1) -> dict:
        """Add a product to the active shopping cart."""
        product = self._catalog.get_product(product_id)
        if quantity <= 0:
            raise ValueError("Quantity must be positive.")
        if product.inventory < quantity:
            raise ValueError(
                f"Only {product.inventory} units of {product.name} are available."
            )
        self._cart().add_item(product, quantity)
        return {
            "message": f"Added {quantity} x {product.name} to cart.",
            "cart_total": self._cart().total(),
        }

    @is_tool(ToolType.READ)
    def view_cart(self) -> dict:
        """Return the current cart contents with subtotals."""
        cart = self._cart()
        items = []
        for item in cart.items.values():
            product = self._catalog.get_product(item.product_id)
            items.append(
                {
                    "product_id": item.product_id,
                    "product_name": product.name,
                    "quantity": item.quantity,
                    "unit_price": item.unit_price,
                    "subtotal": item.subtotal(),
                    "added_at": item.added_at.isoformat(),
                }
            )
        return {"items": items, "cart_total": cart.total(), "updated_at": cart.last_updated.isoformat()}

    @is_tool(ToolType.WRITE)
    def remove_from_cart(self, product_id: str, quantity: Optional[int] = None) -> dict:
        """Remove an item entirely or reduce the quantity."""
        cart = self._cart()
        cart.remove_item(product_id, quantity=quantity)
        return {
            "message": f"Removed {'all' if quantity is None else quantity} units of {product_id} from cart.",
            "cart_total": cart.total(),
        }

    # Wishlist ----------------------------------------------------------------
    @is_tool(ToolType.WRITE)
    def manage_wishlist(self, action: str, product_id: Optional[str] = None) -> dict:
        """Add/remove/list wishlist entries."""
        wishlist = self._account.wishlist
        normalized = action.lower()
        if normalized == "list":
            return {"wishlist": list(wishlist.product_ids)}
        if not product_id:
            raise ValueError("product_id is required unless action == 'list'.")
        if normalized == "add":
            self._catalog.get_product(product_id)  # ensure valid
            wishlist.add(product_id)
            return {"message": f"{product_id} added to wishlist."}
        if normalized == "remove":
            wishlist.remove(product_id)
            return {"message": f"{product_id} removed from wishlist."}
        raise ValueError(f"Unsupported action '{action}'. Use add/remove/list.")

    # Saved info --------------------------------------------------------------
    @is_tool(ToolType.READ)
    def view_saved_addresses(self) -> list[dict]:
        """List all saved shipping addresses."""
        results = []
        for address in self._account.saved_addresses.values():
            results.append(
                {
                    "address_id": address.id_,
                    "name": address.full_name,
                    "line1": address.line1,
                    "line2": address.line2,
                    "city": address.city,
                    "state": address.state,
                    "postal_code": address.postal_code,
                    "country": address.country,
                    "phone_number": address.phone_number,
                    "label": address.label,
                }
            )
        return results

    @is_tool(ToolType.READ)
    def view_saved_payment_methods(self) -> list[dict]:
        """List saved payment methods with masked numbers."""
        results = []
        for method in self._account.saved_payment_methods.values():
            results.append(
                {
                    "payment_id": method.id_,
                    "brand": method.brand.value,
                    "last_four": method.last_four,
                    "expiration": f"{method.expiration_month:02d}/{method.expiration_year}",
                    "cardholder": method.cardholder_name,
                    "nickname": method.nickname,
                }
            )
        return results

    # Orders ------------------------------------------------------------------
    @is_tool(ToolType.WRITE)
    def place_order(
        self,
        shipping_address_id: Optional[str] = None,
        payment_method_id: Optional[str] = None,
        shipping_fee: float = 0.0,
        taxes: float = 0.0,
        notes: Optional[str] = None,
    ) -> dict:
        """Convert the current cart contents into an order and clear the cart."""
        cart = self._cart()
        if not cart.items:
            raise ValueError("Cart is empty.")
        address = self._resolve_address(shipping_address_id)
        payment = self._resolve_payment(payment_method_id)
        items: list[AmazonOrderItem] = []
        for cart_item in cart.items.values():
            product = self._catalog.get_product(cart_item.product_id)
            if product.inventory < cart_item.quantity:
                raise ValueError(
                    f"Insufficient inventory for {product.name}: {product.inventory} available."
                )
        for cart_item in cart.items.values():
            product = self._catalog.get_product(cart_item.product_id)
            product.adjust_inventory(-cart_item.quantity)
            items.append(
                AmazonOrderItem(
                    product_id=product.id_,
                    product_name=product.name,
                    quantity=cart_item.quantity,
                    unit_price=cart_item.unit_price,
                )
            )
        subtotal = sum(item.subtotal() for item in items)
        order_id = f"ORD-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6].upper()}"
        order = AmazonOrder(
            id_=order_id,
            placed_at=datetime.utcnow(),
            status=OrderStatus.PROCESSING,
            items=items,
            shipping_address_id=address.id_,
            payment_method_id=payment.id_,
            subtotal=subtotal,
            shipping_fee=shipping_fee,
            taxes=taxes,
            notes=notes,
        )
        self._order_history().add_order(order)
        cart.clear()
        return {
            "order_id": order.id_,
            "status": order.status.value,
            "subtotal": order.subtotal,
            "shipping_fee": order.shipping_fee,
            "taxes": order.taxes,
            "total": order.total,
        }

    @is_tool(ToolType.READ)
    def search_order_history(self, keyword: Optional[str] = None) -> list[dict]:
        """Search existing orders by keyword (id or product name)."""
        results = []
        for order in self._order_history().find_orders(keyword=keyword):
            results.append(
                {
                    "order_id": order.id_,
                    "placed_at": order.placed_at.isoformat(),
                    "status": order.status.value,
                    "total": order.total,
                    "items": [
                        {"product_id": item.product_id, "name": item.product_name, "quantity": item.quantity}
                        for item in order.items
                    ],
                }
            )
        return results

    @is_tool(ToolType.READ)
    def view_order_details(self, order_id: str) -> dict:
        """Return the full details for a specific order."""
        order = self._order_history().get_order(order_id)
        return {
            "order_id": order.id_,
            "placed_at": order.placed_at.isoformat(),
            "status": order.status.value,
            "shipping_address_id": order.shipping_address_id,
            "payment_method_id": order.payment_method_id,
            "subtotal": order.subtotal,
            "shipping_fee": order.shipping_fee,
            "taxes": order.taxes,
            "total": order.total,
            "items": [
                {
                    "product_id": item.product_id,
                    "name": item.product_name,
                    "quantity": item.quantity,
                    "unit_price": item.unit_price,
                    "line_total": item.subtotal(),
                }
                for item in order.items
            ],
            "notes": order.notes,
        }

    # Reviews -----------------------------------------------------------------
    @is_tool(ToolType.WRITE)
    def post_review(
        self,
        product_id: str,
        rating: int,
        title: str,
        body: str,
        reviewer_name: str,
        reviewer_email: str,
    ) -> dict:
        """Attach a product review and update average ratings."""
        product = self._catalog.get_product(product_id)
        if not (1 <= rating <= 5):
            raise ValueError("Rating must be between 1 and 5.")
        review = AmazonProductReview(
            reviewer_name=reviewer_name,
            reviewer_email=reviewer_email,
            rating=rating,
            title=title,
            body=body,
            created_at=datetime.utcnow(),
        )
        product.register_review(review)
        return {
            "message": f"Review submitted for {product.name}.",
            "new_average_rating": round(product.average_rating, 2),
            "num_ratings": product.num_ratings,
        }
