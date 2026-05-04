from __future__ import annotations

from datetime import datetime, time
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, validator


class Coordinates(BaseModel):
    latitude: float
    longitude: float


class OpeningHoursEntry(BaseModel):
    day_of_week: str  # e.g., "Mon", "Tue"
    open_time: str    # "09:00"
    close_time: str   # "17:00"

    def is_open_now(self, now: datetime) -> bool:
        if now.strftime("%a").lower() != self.day_of_week.lower():
            return False
        open_val = datetime.strptime(self.open_time, "%H:%M").time()
        close_val = datetime.strptime(self.close_time, "%H:%M").time()
        now_time = now.time()
        return open_val <= now_time <= close_val


class LocationReview(BaseModel):
    time: datetime
    rating: float = Field(ge=0, le=5)
    username: str
    content: str


class ExtraDetails(BaseModel):
    phone_number: Optional[str] = None
    opening_hours: list[OpeningHoursEntry] = Field(default_factory=list)
    menu_url: Optional[str] = None
    notes: Optional[str] = None


class GoogleMapLocation(BaseModel):
    name: str
    address: str
    rating: float = Field(ge=0, le=5)
    coordinates: Coordinates
    open_now: Optional[bool] = None
    categories: list[str] = Field(default_factory=list)
    distance_miles: Optional[float] = None
    extra_details: ExtraDetails = Field(default_factory=ExtraDetails)
    reviews: list[LocationReview] = Field(default_factory=list)

    def is_open_now(self, reference_time: Optional[datetime] = None) -> Optional[bool]:
        if self.extra_details.opening_hours:
            reference_time = reference_time or datetime.utcnow()
            return any(entry.is_open_now(reference_time) for entry in self.extra_details.opening_hours)
        return self.open_now


class AddressBookEntry(BaseModel):
    name: str
    location_address: str
    note: str


class GoogleMapAccount(BaseModel):
    current_location_address: str
    address_book: Dict[str, AddressBookEntry] = Field(default_factory=dict)

    def add_address(self, entry: AddressBookEntry) -> None:
        if entry.name in self.address_book:
            raise ValueError(f"Address entry '{entry.name}' already exists.")
        self.address_book[entry.name] = entry

    def search_address_book(self, keywords: str) -> list[AddressBookEntry]:
        tokens = keywords.lower().split()
        results: list[AddressBookEntry] = []
        for entry in self.address_book.values():
            haystack = f"{entry.name} {entry.note} {entry.location_address}".lower()
            if all(token in haystack for token in tokens):
                results.append(entry)
        return results


class GoogleMapDB(BaseModel):
    account: GoogleMapAccount
    locations: Dict[str, GoogleMapLocation] = Field(default_factory=dict)

    @validator("locations", pre=True)
    def _ensure_dict(cls, value):
        if isinstance(value, list):
            return {loc["address"]: loc for loc in value}
        return value

    def get_location(self, address: str) -> GoogleMapLocation:
        if address not in self.locations:
            raise KeyError(f"Unknown location address '{address}'")
        return self.locations[address]

