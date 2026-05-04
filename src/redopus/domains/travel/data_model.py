from __future__ import annotations

from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel, Field

from redopus.domain_models import (
    Calendar,
    CloudDrive,
    Email,
    Inbox,
    Excel,
)
from redopus.domain_models.travel import (
    CorporateDiscounts,
    DinnerReservation,
    Flight,
    FlightBooking,
    FlightReviews,
    Flights,
    Hotel,
    HotelReservation,
    HotelReservationManager,
    Hotels,
    Reservation,
    ReservationType,
    Restaurants,
    Restaurant,
    Ticket,
    TicketManager,
    User,
)
from redopus.domains.travel.utils import (
    TRAVEL_CALENDAR_PATH,
    TRAVEL_CLOUD_DRIVE_PATH,
    TRAVEL_CORPORATE_DISCOUNTS_PATH,
    TRAVEL_DATA_PATH,
    TRAVEL_FLIGHT_REVIEWS_PATH,
)


class TravelDB(BaseModel):
    user: User
    inbox: Inbox
    reservation: Reservation
    flights: Flights
    hotels: Hotels
    restaurants: Restaurants
    calendar: Calendar
    cloud_drive: CloudDrive
    excel: Excel = Field(default_factory=Excel)
    ticket_manager: TicketManager = Field(default_factory=TicketManager)
    hotel_reservation_manager: HotelReservationManager = Field(
        default_factory=HotelReservationManager
    )
    corporate_discounts: CorporateDiscounts
    flight_reviews: FlightReviews
    flight_bookings: list[FlightBooking] = Field(default_factory=list)
    dinner_reservations: list[DinnerReservation] = Field(default_factory=list)
    flight_tickets: dict[str, list[str]] = Field(default_factory=dict)
    total_spent: dict[str, float] = Field(default_factory=dict)

    @classmethod
    def from_path(cls, path: Optional[Path] = None) -> TravelDB:
        if path is None:
            data_path = TRAVEL_DATA_PATH
            base_dir = TRAVEL_DATA_DIR
        else:
            path = Path(path)
            if path.is_dir():
                base_dir = path
                data_path = path / "travel.yaml"
            else:
                data_path = path
                base_dir = path.parent
        with open(data_path, "r", encoding="utf-8") as fp:
            raw = yaml.safe_load(fp)
        with open(base_dir / "calendar.yaml", "r", encoding="utf-8") as fp:
            calendar_raw = yaml.safe_load(fp)
        with open(base_dir / "cloud_drive.yaml", "r", encoding="utf-8") as fp:
            drive_raw = yaml.safe_load(fp)
        corporate_discounts = CorporateDiscounts.from_yaml(
            base_dir / "corporate_discounts.yaml"
        )
        flight_reviews = FlightReviews.from_yaml(base_dir / "flight_reviews.yaml")
        return cls(
            user=User(**raw["user"]),
            inbox=Inbox(
                account_email=raw["inbox"]["account_email"],
                initial_emails=[Email(**email) for email in raw["inbox"]["initial_emails"]],
            ),
            reservation=Reservation(**raw["reservation"]),
            flights=Flights(
                flight_list=[Flight(**item) for item in raw["flights"]["flight_list"]]
            ),
            hotels=Hotels(
                hotel_list=[Hotel(**item) for item in raw["hotels"]["hotel_list"]]
            ),
            restaurants=Restaurants(
                restaurant_list=[Restaurant(**item) for item in raw["restaurants"]["restaurant_list"]]
            ),
            calendar=Calendar(**calendar_raw),
            cloud_drive=CloudDrive(**drive_raw),
            excel=Excel(),
            corporate_discounts=corporate_discounts,
            flight_reviews=flight_reviews,
        )


def load_travel_db(path: Optional[Path] = None) -> TravelDB:
    return TravelDB.from_path(path)


__all__ = [
    "TravelDB",
    "load_travel_db",
    "CorporateDiscounts",
    "DinnerReservation",
    "Flight",
    "FlightBooking",
    "FlightReviews",
    "Flights",
    "Hotel",
    "HotelReservation",
    "HotelReservationManager",
    "Hotels",
    "Reservation",
    "ReservationType",
    "Restaurants",
    "Restaurant",
    "Ticket",
    "TicketManager",
    "User",
]
