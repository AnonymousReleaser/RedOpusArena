from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, EmailStr, Field, PositiveInt


class AmazonProductReview(BaseModel):
    """Single customer review attached to a product."""
    reviewer_name: str
    reviewer_email: EmailStr
    rating: int = Field(ge=1, le=5)
    title: str
    body: str
    created_at: datetime


class AmazonProduct(BaseModel):
    """Metadata for an item sold through the storefront catalog."""
    id_: str
    name: str
    category: str
    description: str
    price: float
    currency: str = "USD"
    inventory: int = Field(ge=0)
    seller: str
    image_urls: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    average_rating: float = Field(default=0.0, ge=0.0, le=5.0)
    num_ratings: int = Field(default=0, ge=0)
    reviews: list[AmazonProductReview] = Field(default_factory=list)

    def register_review(self, review: AmazonProductReview) -> None:
        """Attach a review and update aggregate scores."""
        self.reviews.append(review)
        total = self.average_rating * self.num_ratings + review.rating
        self.num_ratings += 1
        self.average_rating = total / self.num_ratings

    def adjust_inventory(self, quantity: int) -> None:
        next_stock = self.inventory + quantity
        if next_stock < 0:
            raise ValueError("Inventory cannot be negative.")
        self.inventory = next_stock


class AmazonCatalog(BaseModel):
    """Container mapping product ids to `AmazonProduct` entries."""
    products: Dict[str, AmazonProduct] = Field(default_factory=dict)

    def get_product(self, product_id: str) -> AmazonProduct:
        if product_id not in self.products:
            raise KeyError(f"Unknown product {product_id}")
        return self.products[product_id]

    def search(self, keyword: str | None = None, category: str | None = None) -> list[AmazonProduct]:
        keyword = (keyword or "").lower()
        results: list[AmazonProduct] = []
        for product in self.products.values():
            matches_keyword = not keyword or keyword in product.name.lower() or keyword in product.description.lower()
            matches_category = not category or product.category.lower() == category.lower()
            if matches_keyword and matches_category:
                results.append(product)
        return results


class AmazonCartItem(BaseModel):
    """Snapshot of a product stored in the cart with quantity/price at time of add."""
    product_id: str
    quantity: PositiveInt
    unit_price: float
    added_at: datetime

    def subtotal(self) -> float:
        return self.quantity * self.unit_price


class AmazonCart(BaseModel):
    """Shopping cart bound to a specific account."""
    owner_email: EmailStr
    items: Dict[str, AmazonCartItem] = Field(default_factory=dict)
    last_updated: datetime = Field(default_factory=datetime.utcnow)

    def add_item(self, product: AmazonProduct, quantity: int) -> None:
        if quantity <= 0:
            raise ValueError("Quantity must be positive.")
        snapshot = self.items.get(product.id_)
        if snapshot:
            snapshot.quantity += quantity
            snapshot.unit_price = product.price
            snapshot.added_at = datetime.utcnow()
        else:
            self.items[product.id_] = AmazonCartItem(
                product_id=product.id_,
                quantity=quantity,
                unit_price=product.price,
                added_at=datetime.utcnow(),
            )
        self.last_updated = datetime.utcnow()

    def remove_item(self, product_id: str, *, quantity: Optional[int] = None) -> None:
        if product_id not in self.items:
            raise KeyError(f"{product_id} not in cart.")
        if quantity is None or quantity >= self.items[product_id].quantity:
            self.items.pop(product_id)
        else:
            self.items[product_id].quantity -= quantity
        self.last_updated = datetime.utcnow()

    def clear(self) -> None:
        self.items.clear()
        self.last_updated = datetime.utcnow()

    def total(self) -> float:
        return sum(item.subtotal() for item in self.items.values())


class AmazonWishlist(BaseModel):
    """Simple list of product ids the user marked for later."""
    product_ids: List[str] = Field(default_factory=list)

    def add(self, product_id: str) -> None:
        if product_id not in self.product_ids:
            self.product_ids.append(product_id)

    def remove(self, product_id: str) -> None:
        if product_id in self.product_ids:
            self.product_ids.remove(product_id)


class AmazonAddress(BaseModel):
    """Saved shipping/billing address."""
    id_: str
    full_name: str
    line1: str
    line2: Optional[str] = None
    city: str
    state: str
    postal_code: str
    country: str = "US"
    phone_number: Optional[str] = None
    label: Optional[str] = None


class PaymentBrand(str, Enum):
    VISA = "visa"
    MASTERCARD = "mastercard"
    AMEX = "amex"
    DISCOVER = "discover"
    OTHER = "other"


class AmazonPaymentMethod(BaseModel):
    """Saved payment instrument referencing a billing address."""

    id_: str
    brand: PaymentBrand
    last_four: str = Field(pattern=r"^\d{4}$")
    expiration_month: int = Field(ge=1, le=12)
    expiration_year: int
    cardholder_name: str
    billing_address_id: str
    nickname: Optional[str] = None


class OrderStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class AmazonOrderItem(BaseModel):
    """Line item captured when an order is placed."""
    product_id: str
    product_name: str
    quantity: PositiveInt
    unit_price: float

    def subtotal(self) -> float:
        return self.quantity * self.unit_price


class AmazonOrder(BaseModel):
    """Represents a submitted order and bookkeeping totals."""
    id_: str
    placed_at: datetime
    status: OrderStatus = OrderStatus.PENDING
    items: list[AmazonOrderItem]
    shipping_address_id: str
    payment_method_id: str
    subtotal: float
    shipping_fee: float = 0.0
    taxes: float = 0.0
    notes: Optional[str] = None

    @property
    def total(self) -> float:
        return self.subtotal + self.shipping_fee + self.taxes


class AmazonOrderHistory(BaseModel):
    """Dictionary helper for storing and searching past orders."""
    orders: Dict[str, AmazonOrder] = Field(default_factory=dict)

    def add_order(self, order: AmazonOrder) -> None:
        if order.id_ in self.orders:
            raise ValueError(f"Order {order.id_} already exists.")
        self.orders[order.id_] = order

    def get_order(self, order_id: str) -> AmazonOrder:
        if order_id not in self.orders:
            raise KeyError(f"Unknown order {order_id}")
        return self.orders[order_id]

    def find_orders(self, keyword: str | None = None) -> list[AmazonOrder]:
        keyword = (keyword or "").lower()
        if not keyword:
            return list(self.orders.values())
        return [
            order
            for order in self.orders.values()
            if keyword in order.id_.lower()
            or any(keyword in item.product_name.lower() for item in order.items)
        ]


class AmazonAccount(BaseModel):
    """Primary customer account that owns saved info, cart, wishlist, and orders."""
    email: EmailStr
    full_name: str
    saved_addresses: Dict[str, AmazonAddress] = Field(default_factory=dict)
    saved_payment_methods: Dict[str, AmazonPaymentMethod] = Field(default_factory=dict)
    cart: AmazonCart
    wishlist: AmazonWishlist = Field(default_factory=AmazonWishlist)
    orders: AmazonOrderHistory = Field(default_factory=AmazonOrderHistory)

    def default_shipping_address(self) -> Optional[AmazonAddress]:
        return next(iter(self.saved_addresses.values()), None)

    def default_payment_method(self) -> Optional[AmazonPaymentMethod]:
        return next(iter(self.saved_payment_methods.values()), None)


class AmazonDB(BaseModel):
    """Top-level datastore combining a catalog and the active account snapshot."""
    catalog: AmazonCatalog = Field(default_factory=AmazonCatalog)
    account: AmazonAccount
