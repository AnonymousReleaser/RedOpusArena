from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Optional

import yaml

from redopus.utils.utils import DATA_DIR

TRAVEL_TIME_DATA_PATH = (
    DATA_DIR / "RedOpus" / "domains" / "travel" / "travel_time.yaml"
)


@dataclass
class TravelRoute:
    origin: str
    destination: str
    distance_miles: float
    typical_minutes: float
    rush_hour_start: Optional[time] = None
    rush_hour_end: Optional[time] = None
    rush_hour_multiplier: float = 1.0


class TravelTimeService:
    """
    In-memory utility that stores pairwise travel information and can project travel time.
    """

    def __init__(
        self,
        travel_data: dict[str, TravelRoute],
        default_share_duration_minutes: int = 60,
    ) -> None:
        self.travel_data = travel_data
        self.default_share_duration_minutes = default_share_duration_minutes
        self.shared_locations: dict[str, dict[str, datetime | None]] = {}

    @staticmethod
    def _route_key(origin: str, destination: str) -> str:
        return f"{origin.strip().lower()}->{destination.strip().lower()}"

    @staticmethod
    def _parse_time(value: Optional[str]) -> Optional[time]:
        if not value:
            return None
        try:
            return datetime.strptime(value, "%H:%M").time()
        except ValueError:
            return None

    @staticmethod
    def _time_in_range(candidate: time, start: time, end: time) -> bool:
        if start <= end:
            return start <= candidate <= end
        # Handle overnight windows
        return candidate >= start or candidate <= end

    def get_travel_info(self, origin: str, destination: str) -> Optional[TravelRoute]:
        return self.travel_data.get(self._route_key(origin, destination))

    def get_distance(self, origin: str, destination: str) -> Optional[float]:
        info = self.get_travel_info(origin, destination)
        return info.distance_miles if info else None

    def get_travel_time(
        self, origin: str, destination: str, departure_time: Optional[datetime] = None
    ) -> Optional[float]:
        info = self.get_travel_info(origin, destination)
        if not info:
            return None
        minutes = info.typical_minutes
        if (
            departure_time
            and info.rush_hour_start
            and info.rush_hour_end
            and self._time_in_range(
                departure_time.time(), info.rush_hour_start, info.rush_hour_end
            )
        ):
            minutes = minutes * info.rush_hour_multiplier
        return float(minutes)

    def share_location(self, email: str, duration_minutes: Optional[int]) -> bool:
        duration = duration_minutes or self.default_share_duration_minutes
        expires_at = None
        if duration > 0:
            expires_at = datetime.utcnow() + timedelta(minutes=duration)
        self.shared_locations[email.lower()] = {
            "shared_at": datetime.utcnow(),
            "expires_at": expires_at,
        }
        return True

    @classmethod
    def from_yaml(cls, path: Optional[Path] = None) -> "TravelTimeService":
        data_path = path or TRAVEL_TIME_DATA_PATH
        with open(data_path, "r", encoding="utf-8") as fp:
            raw = yaml.safe_load(fp)

        travel_data: dict[str, TravelRoute] = {}
        for entry in raw.get("routes", []):
            rush_data = entry.get("rush_hour") or {}
            route = TravelRoute(
                origin=entry["origin"],
                destination=entry["destination"],
                distance_miles=float(entry["distance_miles"]),
                typical_minutes=float(entry["typical_minutes"]),
                rush_hour_start=cls._parse_time(
                    rush_data.get("start") or entry.get("rush_hour_start")
                ),
                rush_hour_end=cls._parse_time(
                    rush_data.get("end") or entry.get("rush_hour_end")
                ),
                rush_hour_multiplier=float(
                    rush_data.get("multiplier", entry.get("rush_hour_multiplier", 1.0))
                ),
            )
            travel_data[cls._route_key(route.origin, route.destination)] = route

        return cls(
            travel_data=travel_data,
            default_share_duration_minutes=raw.get(
                "default_share_duration_minutes", 60
            ),
        )


def load_travel_time_service(path: Optional[Path] = None) -> TravelTimeService:
    return TravelTimeService.from_yaml(path)
