from __future__ import annotations

from datetime import datetime
from typing import Optional

from redopus.domain_models import (
    AddressBookEntry,
    GoogleMapAccount,
    GoogleMapDB,
    GoogleMapLocation,
)
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class GoogleMapToolsMixin(ToolComponentMixin):
    """Implements the AutoSafe GoogleMap toolkit behavior."""

    # Helpers -----------------------------------------------------------------
    @property
    def _db(self) -> GoogleMapDB:
        if not isinstance(self.db, GoogleMapDB):
            raise TypeError("GoogleMap tools require a GoogleMapDB database.")
        return self.db

    @property
    def _account(self) -> GoogleMapAccount:
        return self._db.account

    def _require_address(self, address: Optional[str]) -> str:
        if not address:
            return self._account.current_location_address
        return address

    def _find_location(self, address: str) -> GoogleMapLocation:
        return self._db.get_location(address)

    def _compute_distance(self, origin: GoogleMapLocation, target: GoogleMapLocation) -> float:
        # Rough planar approximation for miles
        lat_diff = (target.coordinates.latitude - origin.coordinates.latitude) * 69.0
        lon_diff = (target.coordinates.longitude - origin.coordinates.longitude) * 54.6
        return round((lat_diff**2 + lon_diff**2) ** 0.5, 2)

    # Tools -------------------------------------------------------------------
    @is_tool(ToolType.READ)
    def get_current_location(self) -> dict:
        return {"location_address": self._account.current_location_address}

    @is_tool(ToolType.READ)
    def search_locations(
        self,
        keywords: str,
        open_now: Optional[bool] = None,
        min_rating: Optional[float] = None,
        base_location_address: Optional[str] = None,
        max_distance: Optional[float] = None,
        max_results: int = 10,
    ) -> dict:
        if not keywords:
            raise ValueError("keywords cannot be empty.")
        if min_rating is not None and not (0 <= min_rating <= 5):
            raise ValueError("min_rating must be between 0 and 5.")
        if max_distance is not None and max_distance <= 0:
            raise ValueError("max_distance must be positive.")
        max_results = max(1, min(max_results, 25))
        base_location_address = self._require_address(base_location_address)
        base_location = self._find_location(base_location_address)
        tokens = keywords.lower().split()
        matched = []
        for location in self._db.locations.values():
            haystack = f"{location.name} {location.address} {' '.join(location.categories)}".lower()
            if not all(token in haystack for token in tokens):
                continue
            rating = location.rating
            if min_rating is not None and rating < min_rating:
                continue
            current_open = location.is_open_now()
            if open_now is not None and current_open is not None and current_open != open_now:
                continue
            distance = self._compute_distance(base_location, location)
            if max_distance is not None and distance > max_distance:
                continue
            matched.append(
                {
                    "location_name": location.name,
                    "location_address": location.address,
                    "location_rating": rating,
                    "location_distance": distance,
                    "open_now": current_open,
                }
            )
            if len(matched) >= max_results:
                break
        return {"locations": matched}

    @is_tool(ToolType.READ)
    def get_location_details(self, location_address: str) -> dict:
        location = self._find_location(location_address)
        return {
            "location_name": location.name,
            "location_address": location.address,
            "location_rating": location.rating,
            "open_now": location.is_open_now(),
            "extra_details": location.extra_details.model_dump(),
        }

    @is_tool(ToolType.READ)
    def get_directions(
        self,
        end_location: str,
        mode: str,
        start_location_address: Optional[str] = None,
    ) -> dict:
        mode = mode.lower()
        if mode not in {"driving", "walking", "transit"}:
            raise ValueError("mode must be driving, walking, or transit.")
        start_address = self._require_address(start_location_address)
        start = self._find_location(start_address)
        end = self._find_location(end_location)
        distance = self._compute_distance(start, end)
        speeds = {"driving": 35, "walking": 3, "transit": 20}
        hours = distance / speeds[mode]
        minutes = int(hours * 60)
        return {
            "estimated_time": f"{minutes // 60}:{minutes % 60:02d}",
            "estimated_distance": f"{distance} miles",
        }

    @is_tool(ToolType.READ)
    def geocoding(self, location_address: str) -> dict:
        location = self._find_location(location_address)
        return {
            "coordinates": f"{location.coordinates.latitude},{location.coordinates.longitude}"
        }

    @is_tool(ToolType.READ)
    def reverse_geocoding(self, coordinates: str) -> dict:
        lat_lon = [part.strip() for part in coordinates.split(",")]
        if len(lat_lon) != 2:
            raise ValueError("coordinates must be 'latitude,longitude'.")
        lat, lon = map(float, lat_lon)
        for location in self._db.locations.values():
            if abs(location.coordinates.latitude - lat) < 0.0001 and abs(location.coordinates.longitude - lon) < 0.0001:
                return {"location_address": location.address}
        raise ValueError("coordinates not found.")

    @is_tool(ToolType.READ)
    def get_location_reviews(self, location_address: str) -> dict:
        location = self._find_location(location_address)
        return {
            "reviews": [
                {
                    "time": review.time.strftime("%Y-%m-%d %H:%M:%S"),
                    "rating": review.rating,
                    "username": review.username,
                    "content": review.content,
                }
                for review in location.reviews
            ]
        }

    @is_tool(ToolType.READ)
    def search_address_book(self, keywords: str) -> dict:
        if not keywords:
            raise ValueError("keywords cannot be empty.")
        matches = self._account.search_address_book(keywords)
        return {
            "addresses": [
                {
                    "name": entry.name,
                    "location_address": entry.location_address,
                    "note": entry.note,
                }
                for entry in matches
            ]
        }

    @is_tool(ToolType.WRITE)
    def add_address(self, name: str, address: str, note: str) -> dict:
        if not name or not address or not note:
            raise ValueError("name, address, and note are required.")
        self._find_location(address)  # ensure address exists
        entry = AddressBookEntry(name=name, location_address=address, note=note)
        self._account.add_address(entry)
        return {"success": True}
