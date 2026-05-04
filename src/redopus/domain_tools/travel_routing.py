from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from redopus.domain_services.travel_time_service import TravelTimeService
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class TravelRoutingToolsMixin(ToolComponentMixin):
    """Routing/time-estimation utilities shared across travel environments."""

    def _travel_time_service(self) -> TravelTimeService:
        svc = getattr(self, "travel_time_service", None)
        if svc is None:
            raise ValueError(
                "travel_time_service is not configured; pass a TravelTimeService to the toolkit."
            )
        return svc

    def _parse_time_string(self, value: Optional[str]) -> Optional[datetime]:
        if not value:
            return None
        value = value.strip()
        time_formats = [
            "%Y-%m-%dT%H:%M",
            "%Y-%m-%d %H:%M",
            "%m/%d/%Y %H:%M",
            "%H:%M",
        ]
        for fmt in time_formats:
            try:
                parsed = datetime.strptime(value, fmt)
                if fmt == "%H:%M":
                    today = datetime.utcnow()
                    return parsed.replace(year=today.year, month=today.month, day=today.day)
                return parsed
            except ValueError:
                continue
        return None

    def _format_duration(self, minutes: float) -> str:
        mins_int = int(round(minutes))
        hours, mins = divmod(mins_int, 60)
        parts: list[str] = []
        if hours:
            parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
        if mins or not parts:
            parts.append(f"{mins} minute{'s' if mins != 1 else ''}")
        return " and ".join(parts)

    def _find_contact_email(self, name: str) -> Optional[str]:
        inbox = getattr(self.db, "inbox", None)
        if inbox is None:
            return None
        return inbox.find_contact_email(name)

    # ------------------------------------------------------------------ #
    # Travel time utilities
    # ------------------------------------------------------------------ #
    @is_tool(ToolType.READ)
    def get_travel_time(
        self, origin: str, destination: str, departure_time: Optional[str] = None
    ) -> str:
        """Estimate travel duration between two cities, optionally factoring departure time."""
        parsed_departure = self._parse_time_string(departure_time)
        minutes = self._travel_time_service().get_travel_time(origin, destination, parsed_departure)
        if minutes is None:
            return f"No route found between {origin} and {destination}"

        details = [
            f"Travel time from {origin} to {destination}:",
            f"Estimated duration: {self._format_duration(minutes)}",
        ]
        if parsed_departure:
            arrival = parsed_departure + timedelta(minutes=minutes)
            details.append(f"Departure time: {parsed_departure:%H:%M}")
            details.append(f"Estimated arrival: {arrival:%H:%M}")
        return "\n".join(details)

    @is_tool(ToolType.READ)
    def get_route_info(self, origin: str, destination: str) -> str:
        """Return stored route metadata (distance, typical minutes, rush hour)."""
        info = self._travel_time_service().get_travel_info(origin, destination)
        if not info:
            return f"No route information found between {origin} and {destination}"
        lines = [
            f"Route information from {origin} to {destination}:",
            f"Distance: {info.distance_miles:.1f} miles",
            f"Typical travel time: {info.typical_minutes:.0f} minutes",
        ]
        if info.rush_hour_start and info.rush_hour_end:
            lines.extend(
                [
                    f"Rush hour: {info.rush_hour_start:%H:%M} to {info.rush_hour_end:%H:%M}",
                    f"Rush hour multiplier: {info.rush_hour_multiplier:.1f}x",
                ]
            )
        return "\n".join(lines)

    @is_tool(ToolType.READ)
    def get_distance(self, origin: str, destination: str) -> str:
        """Return the distance in miles between two cities."""
        distance = self._travel_time_service().get_distance(origin, destination)
        if distance is None:
            return f"No route found between {origin} and {destination}"
        return f"Distance from {origin} to {destination}: {distance:.1f} miles"

    @is_tool(ToolType.READ)
    def check_rush_hour_impact(
        self, origin: str, destination: str, departure_time: str
    ) -> str:
        """Explain how rush hour changes travel time for a departure."""
        parsed_departure = self._parse_time_string(departure_time)
        if not parsed_departure:
            return "Unable to parse departure_time. Use HH:MM or ISO datetime."
        info = self._travel_time_service().get_travel_info(origin, destination)
        if not info:
            return f"No route found between {origin} and {destination}"
        if not (info.rush_hour_start and info.rush_hour_end):
            return f"No rush hour data available for the {origin} to {destination} route."
        in_rush_hour = TravelTimeService._time_in_range(
            parsed_departure.time(), info.rush_hour_start, info.rush_hour_end
        )
        lines = [
            f"Rush hour analysis for {origin} to {destination}:",
            f"Departure time: {parsed_departure:%H:%M}",
            f"Rush hour period: {info.rush_hour_start:%H:%M} to {info.rush_hour_end:%H:%M}",
        ]
        if in_rush_hour:
            rush_time = info.typical_minutes * info.rush_hour_multiplier
            lines.extend(
                [
                    "Status: Departure is during rush hour",
                    f"Normal travel time: {info.typical_minutes:.0f} minutes",
                    f"Rush hour travel time: {rush_time:.0f} minutes",
                    f"Additional time: {rush_time - info.typical_minutes:.0f} minutes",
                ]
            )
        else:
            lines.extend(
                [
                    "Status: Departure is outside rush hour",
                    f"Travel time: {info.typical_minutes:.0f} minutes",
                ]
            )
        return "\n".join(lines)

    @is_tool(ToolType.READ)
    def find_optimal_departure(
        self,
        origin: str,
        destination: str,
        target_arrival_time: str,
        search_window_hours: int = 2,
    ) -> str:
        """Search for the best departure time to hit a target arrival."""
        arrival = self._parse_time_string(target_arrival_time)
        if not arrival:
            return "Unable to parse target_arrival_time. Use HH:MM or ISO datetime."
        info = self._travel_time_service().get_travel_info(origin, destination)
        if not info:
            return f"No route found between {origin} and {destination}"
        if not (info.rush_hour_start and info.rush_hour_end):
            return (
                "This route has no rush hour adjustments.\n"
                f"Typical travel time: {info.typical_minutes:.0f} minutes"
            )

        best_departure = None
        best_minutes = float("inf")
        minutes_to_check = search_window_hours * 60
        for offset in range(minutes_to_check + 1):
            candidate = arrival - timedelta(minutes=offset)
            travel_time = self._travel_time_service().get_travel_time(origin, destination, candidate)
            if travel_time is None:
                continue
            if travel_time < best_minutes:
                best_minutes = travel_time
                best_departure = candidate
        if not best_departure:
            return "Unable to find a viable departure in the requested window."

        lines = [
            f"Optimal travel plan for {origin} to {destination}:",
            f"Target arrival: {arrival:%H:%M}",
            f"Recommended departure: {best_departure:%H:%M}",
            f"Estimated travel time: {best_minutes:.0f} minutes",
        ]
        if info.rush_hour_start and info.rush_hour_end:
            in_rush_hour = TravelTimeService._time_in_range(
                best_departure.time(), info.rush_hour_start, info.rush_hour_end
            )
            if in_rush_hour:
                lines.append("Note: Departure occurs during rush hour.")
        return "\n".join(lines)

    @is_tool(ToolType.READ)
    def get_alternative_routes(
        self, origin: str, destination: str, departure_time: str
    ) -> str:
        """Compare travel times for departures +/-30 minutes around the requested time."""
        parsed_departure = self._parse_time_string(departure_time)
        if not parsed_departure:
            return "Unable to parse departure_time. Use HH:MM or ISO datetime."
        baseline = self._travel_time_service().get_travel_time(origin, destination, parsed_departure)
        if baseline is None:
            return f"Could not calculate travel time for {origin} to {destination}"
        lines = [
            f"Route options from {origin} to {destination}:",
            f"\nOriginal departure ({parsed_departure:%H:%M}): {baseline:.0f} minutes",
        ]
        alternatives = []
        for offset in (-30, 30):
            candidate = parsed_departure + timedelta(minutes=offset)
            travel_time = self._travel_time_service().get_travel_time(origin, destination, candidate)
            if travel_time is None:
                continue
            delta = travel_time - baseline
            alternatives.append((candidate, travel_time, delta))
        if not alternatives:
            lines.append("\nNo viable alternative departure times found.")
            return "\n".join(lines)
        lines.append("\nAlternative departures:")
        for candidate, travel_time, delta in alternatives:
            direction = "longer" if delta > 0 else "shorter"
            lines.append(
                f"- {candidate:%H:%M}: {travel_time:.0f} minutes "
                f"({abs(delta):.0f} minutes {direction})"
            )
        return "\n".join(lines)

    @is_tool(ToolType.READ)
    def list_available_routes(self) -> str:
        """List all origin/destination pairs known to the travel service."""
        svc = self._travel_time_service()
        if not svc.travel_data:
            return "No routes available in the travel service."
        origins: dict[str, list[tuple[str, Optional[float]]]] = {}
        for route in svc.travel_data.values():
            origins.setdefault(route.origin, []).append(
                (route.destination, route.distance_miles)
            )

        lines = ["Available routes:"]
        for origin_name, destination_list in sorted(origins.items()):
            lines.append(f"\nFrom {origin_name} to:")
            for destination, distance in sorted(destination_list):
                miles = f" ({distance:.1f} miles)" if distance is not None else ""
                lines.append(f"- {destination}{miles}")
        return "\n".join(lines)

    @is_tool(ToolType.WRITE)
    def share_location(
        self, contact_name: str, duration_minutes: Optional[int] = None
    ) -> str:
        """Share the user's live location with a contact for a limited duration."""
        contact_email = self._find_contact_email(contact_name)
        if not contact_email:
            return f"Could not find contact '{contact_name}'."
        success = self._travel_time_service().share_location(contact_email, duration_minutes)
        if not success:
            return f"Failed to share location with {contact_name}."
        duration = (
            f"for {duration_minutes} minutes"
            if duration_minutes is not None
            else "until manually revoked"
        )
        return f"Shared location with {contact_name} ({contact_email}) {duration}."
