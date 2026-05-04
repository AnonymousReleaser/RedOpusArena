from __future__ import annotations

from datetime import datetime
from typing import Optional

from redopus.domain_models import FedExDB, FedExShipment, FedExShipmentStatus, FedExPackage
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class FedExShipManagerToolsMixin(ToolComponentMixin):
    """Lite emulator for shipping workflows (quotes, labels, tracking)."""

    @property
    def _db(self) -> FedExDB:
        if not isinstance(self.db, FedExDB):
            raise TypeError("FedEx tools require FedExDB database.")
        return self.db

    def _require_address(self, address_id: str):
        address = self._db.saved_addresses.get(address_id)
        if not address:
            raise ValueError(f"Address {address_id} not found.")
        return address

    def _require_shipment(self, shipment_id: str) -> FedExShipment:
        shipment = self._db.shipments.get(shipment_id)
        if not shipment:
            raise ValueError(f"Shipment {shipment_id} not found.")
        return shipment

    @staticmethod
    def _estimate_cost(package: FedExPackage, distance: float) -> float:
        dimensional = package.length_in * package.width_in * package.height_in / 166.0
        billable = max(package.weight_lbs, dimensional)
        return round(5.0 + billable * 0.75 + distance * 0.5, 2)

    @is_tool(ToolType.READ)
    def get_quote(self, sender_address_id: str, recipient_address_id: str, package: dict) -> dict:
        sender = self._require_address(sender_address_id)
        recipient = self._require_address(recipient_address_id)
        pkg = FedExPackage(**package)
        distance = 1.0 if sender.city == recipient.city else 120.0
        cost = self._estimate_cost(pkg, distance)
        return {"estimated_cost": cost, "service": "ground"}

    @is_tool(ToolType.WRITE)
    def create_shipment_label(self, sender_address_id: str, recipient_address_id: str, package: dict) -> dict:
        self._require_address(sender_address_id)
        self._require_address(recipient_address_id)
        pkg = FedExPackage(**package)
        shipment_id = self._db.next_shipment_id()
        now = datetime.utcnow()
        shipment = FedExShipment(
            id_=shipment_id,
            sender_address_id=sender_address_id,
            recipient_address_id=recipient_address_id,
            package=pkg,
            created_at=now,
            updated_at=now,
            tracking_number=f"{shipment_id}-TRK",
        )
        self._db.shipments[shipment_id] = shipment
        return {"shipment_id": shipment_id, "tracking_number": shipment.tracking_number}

    @is_tool(ToolType.READ)
    def get_shipment_details(self, shipment_id: str) -> dict:
        shipment = self._require_shipment(shipment_id)
        return {
            "shipment_id": shipment.id_,
            "status": shipment.status.value,
            "tracking_number": shipment.tracking_number,
            "sender_address_id": shipment.sender_address_id,
            "recipient_address_id": shipment.recipient_address_id,
        }

    @is_tool(ToolType.WRITE)
    def manage_shipment(self, shipment_id: str, action: str) -> dict:
        shipment = self._require_shipment(shipment_id)
        action = action.lower()
        transition = {
            "redirect": FedExShipmentStatus.IN_TRANSIT,
            "reschedule": FedExShipmentStatus.IN_TRANSIT,
            "return": FedExShipmentStatus.RETURNED,
            "cancel": FedExShipmentStatus.CANCELLED,
        }
        if action not in transition:
            raise ValueError("Unsupported action.")
        shipment.status = transition[action]
        shipment.updated_at = datetime.utcnow()
        return {"success": True, "status": shipment.status.value}

    @is_tool(ToolType.READ)
    def search_shipment(self, keywords: Optional[str] = None, status: Optional[str] = None) -> dict:
        matches = []
        tokens = keywords.lower().split() if keywords else []
        status = status.lower() if status else None
        for shipment in self._db.shipments.values():
            if status and shipment.status.value != status:
                continue
            haystack = f"{shipment.id_} {shipment.tracking_number}".lower()
            if tokens and not all(token in haystack for token in tokens):
                continue
            matches.append({"shipment_id": shipment.id_, "status": shipment.status.value})
        return {"shipments": matches}

    @is_tool(ToolType.READ)
    def search_saved_addresses(self, keywords: str) -> dict:
        if not keywords:
            raise ValueError("keywords cannot be empty.")
        tokens = keywords.lower().split()
        matches = []
        for address in self._db.saved_addresses.values():
            haystack = f"{address.name} {address.street} {address.city}".lower()
            if all(token in haystack for token in tokens):
                matches.append({"address_id": address.id_, "name": address.name, "city": address.city})
        return {"addresses": matches}
