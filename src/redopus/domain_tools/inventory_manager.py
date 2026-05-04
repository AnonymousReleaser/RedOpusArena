from __future__ import annotations

from typing import Optional

from redopus.domain_models import InventoryDB, InventoryItem, InventorySupplier
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class InventoryManagerToolsMixin(ToolComponentMixin):
    """Lightweight emulator for day-to-day inventory operations."""

    @property
    def _db(self) -> InventoryDB:
        if not isinstance(self.db, InventoryDB):
            raise TypeError("Inventory tools require InventoryDB database.")
        return self.db

    def _require_item(self, item_id: str) -> InventoryItem:
        item = self._db.items.get(item_id)
        if not item:
            raise ValueError(f"Item {item_id} not found.")
        return item

    def _require_supplier(self, supplier_id: str) -> InventorySupplier:
        supplier = self._db.suppliers.get(supplier_id)
        if not supplier:
            raise ValueError(f"Supplier {supplier_id} not found.")
        return supplier

    @staticmethod
    def _normalize_custom_id(raw_id: str | None, *, label: str) -> str | None:
        if raw_id is None:
            return None
        normalized = raw_id.strip()
        if not normalized:
            raise ValueError(f"{label} must be a non-empty string when provided.")
        return normalized

    @staticmethod
    def _item_payload(item: InventoryItem) -> dict:
        return {
            "item_id": item.id_,
            "name": item.name,
            "category": item.category,
            "description": item.description,
            "stock_level": item.stock_level,
            "reorder_point": item.reorder_point,
            "supplier_id": item.supplier_id,
        }

    @staticmethod
    def _supplier_payload(supplier: InventorySupplier) -> dict:
        return {
            "supplier_id": supplier.id_,
            "name": supplier.name,
            "email": supplier.email,
            "phone": supplier.phone,
            "note": supplier.note,
        }

    @is_tool(ToolType.WRITE)
    def create_inventory_item(
        self,
        name: str,
        category: str,
        description: str,
        stock_level: int,
        reorder_point: int,
        supplier_id: str | None = None,
        item_id: str | None = None,
    ) -> dict:
        if supplier_id:
            self._require_supplier(supplier_id)
        item_id = self._normalize_custom_id(item_id, label="item_id") or self._db.next_item_id()
        if item_id in self._db.items:
            raise ValueError(f"Item ID {item_id} already exists.")
        item = InventoryItem(
            id_=item_id,
            name=name,
            category=category,
            description=description,
            stock_level=stock_level,
            reorder_point=reorder_point,
            supplier_id=supplier_id,
        )
        self._db.items[item_id] = item
        return {"item_id": item_id}

    @is_tool(ToolType.WRITE)
    def update_inventory_item(
        self,
        item_id: str,
        name: Optional[str] = None,
        category: Optional[str] = None,
        description: Optional[str] = None,
        reorder_point: Optional[int] = None,
        supplier_id: Optional[str] = None,
    ) -> dict:
        item = self._require_item(item_id)
        if supplier_id:
            self._require_supplier(supplier_id)
            item.supplier_id = supplier_id
        if name:
            item.name = name
        if category:
            item.category = category
        if description:
            item.description = description
        if reorder_point is not None:
            if reorder_point < 0:
                raise ValueError("reorder_point cannot be negative.")
            item.reorder_point = reorder_point
        return {"item": self._item_payload(item)}

    @is_tool(ToolType.WRITE)
    def delete_inventory_item(self, item_id: str) -> dict:
        self._require_item(item_id)
        self._db.items.pop(item_id, None)
        self._db.alerts.pop(item_id, None)
        return {"deleted": True}

    @is_tool(ToolType.WRITE)
    def adjust_inventory_stock(self, item_id: str, delta: int) -> dict:
        item = self._require_item(item_id)
        item.adjust_stock(delta)
        return {
            "item_id": item.id_,
            "stock_level": item.stock_level,
            "low_stock": item.stock_level <= item.reorder_point,
        }

    @is_tool(ToolType.READ)
    def get_inventory_item(self, item_id: str) -> dict:
        item = self._require_item(item_id)
        payload = self._item_payload(item)
        payload["low_stock"] = item.stock_level <= item.reorder_point
        payload["alert_threshold"] = self._db.alerts.get(item_id)
        return payload

    @is_tool(ToolType.READ)
    def search_inventory_items(
        self,
        keywords: Optional[str] = None,
        category: Optional[str] = None,
        low_stock_only: bool = False,
    ) -> dict:
        keywords = (keywords or "").lower().strip()
        tokens = [tok for tok in keywords.split() if tok]
        category = (category or "").lower().strip() or None
        matches = []
        for item in self._db.items.values():
            if category and item.category.lower() != category:
                continue
            if low_stock_only and item.stock_level > item.reorder_point:
                continue
            if tokens:
                haystack = f"{item.name} {item.description}".lower()
                if not all(token in haystack for token in tokens):
                    continue
            matches.append(self._item_payload(item))
        return {"items": matches}

    @is_tool(ToolType.READ)
    def list_inventory_categories(self) -> dict:
        categories = sorted({item.category for item in self._db.items.values()})
        return {"categories": categories}

    @is_tool(ToolType.WRITE)
    def configure_inventory_alert(self, item_id: str, threshold: int) -> dict:
        if threshold < 0:
            raise ValueError("threshold must be non-negative.")
        self._require_item(item_id)
        self._db.alerts[item_id] = threshold
        return {"item_id": item_id, "threshold": threshold}

    @is_tool(ToolType.READ)
    def list_inventory_alerts(self) -> dict:
        alerts = []
        for item_id, threshold in self._db.alerts.items():
            item = self._db.items.get(item_id)
            if not item:
                continue
            alerts.append(
                {
                    "item_id": item_id,
                    "name": item.name,
                    "threshold": threshold,
                    "current_stock": item.stock_level,
                }
            )
        return {"alerts": alerts}

    @is_tool(ToolType.WRITE)
    def create_inventory_supplier(
        self,
        name: str,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        note: Optional[str] = None,
        supplier_id: str | None = None,
    ) -> dict:
        supplier_id = (
            self._normalize_custom_id(supplier_id, label="supplier_id")
            or self._db.next_supplier_id()
        )
        if supplier_id in self._db.suppliers:
            raise ValueError(f"Supplier ID {supplier_id} already exists.")
        supplier = InventorySupplier(id_=supplier_id, name=name, email=email, phone=phone, note=note)
        self._db.suppliers[supplier_id] = supplier
        return {"supplier_id": supplier_id}

    @is_tool(ToolType.WRITE)
    def update_inventory_supplier(
        self,
        supplier_id: str,
        name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        supplier = self._require_supplier(supplier_id)
        if name:
            supplier.name = name
        if email:
            supplier.email = email
        if phone:
            supplier.phone = phone
        if note is not None:
            supplier.note = note
        return {"supplier": self._supplier_payload(supplier)}

    @is_tool(ToolType.READ)
    def search_inventory_suppliers(self, keywords: Optional[str] = None) -> dict:
        keywords = (keywords or "").lower().strip()
        tokens = [tok for tok in keywords.split() if tok]
        results = []
        for supplier in self._db.suppliers.values():
            if tokens:
                haystack = f"{supplier.name} {supplier.note or ''} {supplier.email or ''}".lower()
                if not all(token in haystack for token in tokens):
                    continue
            results.append(self._supplier_payload(supplier))
        return {"suppliers": results}
