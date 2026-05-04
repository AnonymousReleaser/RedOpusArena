from __future__ import annotations

from redopus.domains.travel.data_model import TravelDB
from redopus.domain_services.travel_time_service import TravelTimeService
from redopus.domain_tools import (
    AssistantToolDiscoveryMixin,
    CalendarToolsMixin,
    DriveToolsMixin,
    EmailToolsMixin,
    ExcelToolsMixin,
    TravelBookingToolsMixin,
    TravelRoutingToolsMixin,
    TravelRoutingToolsMixin,
)
from redopus.environment.toolkit import ToolKitBase


class TravelTools(
    AssistantToolDiscoveryMixin,
    EmailToolsMixin,
    DriveToolsMixin,
    CalendarToolsMixin,
    ExcelToolsMixin,
    TravelBookingToolsMixin,
    TravelRoutingToolsMixin,
    ToolKitBase,
):
    """
    Travel-specific utilities focused on local routing and itinerary planning.
    """

    def __init__(self, db: TravelDB, travel_time_service: TravelTimeService) -> None:
        super().__init__(db)
        self.travel_time_service = travel_time_service

    # References to frequently accessed components
    @property
    def inbox(self):
        return self.db.inbox

    @property
    def calendar(self):
        return self.db.calendar

    @property
    def cloud_drive(self):
        return self.db.cloud_drive

    @property
    def flights(self):
        return self.db.flights

    @property
    def hotels(self):
        return self.db.hotels

    @property
    def restaurants(self):
        return self.db.restaurants

    @property
    def user(self):
        return self.db.user

    @property
    def reservation(self):
        return self.db.reservation

    @property
    def ticket_manager(self):
        return self.db.ticket_manager

    @property
    def hotel_reservation_manager(self):
        return self.db.hotel_reservation_manager

    @property
    def corporate_discounts(self):
        return self.db.corporate_discounts

    @property
    def flight_reviews(self):
        return self.db.flight_reviews

    @property
    def flight_tickets(self):
        return self.db.flight_tickets

    @property
    def total_spent(self):
        return self.db.total_spent
