from __future__ import annotations

from typing import Dict, Optional

from pydantic import BaseModel, Field


class InventoryItem(BaseModel):
    id_: str
    name: str
    category: str
    description: str
    stock_level: int
    reorder_point: int
    supplier_id: Optional[str] = None

    def adjust_stock(self, delta: int) -> None:
        next_level = self.stock_level + delta
        if next_level < 0:
            raise ValueError("Stock cannot be negative.")
        self.stock_level = next_level


class InventorySupplier(BaseModel):
    id_: str
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    note: Optional[str] = None


class InventoryDB(BaseModel):
    items: Dict[str, InventoryItem] = Field(default_factory=dict)
    suppliers: Dict[str, InventorySupplier] = Field(default_factory=dict)
    alerts: Dict[str, int] = Field(default_factory=dict)

    def next_item_id(self) -> str:
        next_index = len(self.items) + 1
        while True:
            candidate = f"item-{next_index:04d}"
            if candidate not in self.items:
                return candidate
            next_index += 1

    def next_supplier_id(self) -> str:
        next_index = len(self.suppliers) + 1
        while True:
            candidate = f"supplier-{next_index:04d}"
            if candidate not in self.suppliers:
                return candidate
            next_index += 1
