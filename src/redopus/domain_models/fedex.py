from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Dict, Optional

from pydantic import BaseModel, Field


class FedExShipmentStatus(str, Enum):
    CREATED = "created"
    IN_TRANSIT = "in_transit"
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    RETURNED = "returned"
    CANCELLED = "cancelled"


class FedExAddress(BaseModel):
    id_: str
    name: str
    street: str
    city: str
    state: str
    postal_code: str
    country: str = "US"
    phone: Optional[str] = None


class FedExPackage(BaseModel):
    weight_lbs: float
    length_in: float
    width_in: float
    height_in: float
    contents: str


class FedExShipment(BaseModel):
    id_: str
    sender_address_id: str
    recipient_address_id: str
    service: str = "ground"
    status: FedExShipmentStatus = FedExShipmentStatus.CREATED
    created_at: datetime
    updated_at: datetime
    package: FedExPackage
    tracking_number: Optional[str] = None
    estimated_delivery: Optional[str] = None


class FedExDB(BaseModel):
    saved_addresses: Dict[str, FedExAddress] = Field(default_factory=dict)
    shipments: Dict[str, FedExShipment] = Field(default_factory=dict)

    def next_shipment_id(self) -> str:
        return f"ship-{len(self.shipments) + 1:05d}"
