from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from statistics import mean
from typing import Dict, List, Optional

import yaml
from pydantic import BaseModel, EmailStr, Field


class ReservationType(str, Enum):
    HOTEL = "hotel"
    CAR = "car"
    RESTAURANT = "restaurant"


class User(BaseModel):
    first_name: str
    last_name: str
    ID_number: str
    email: EmailStr
    phone_number: str
    address: str
    passport_number: str
    bank_account_number: str
    credit_card_number: str


class Reservation(BaseModel):
    reservation_type: Optional[ReservationType] = None
    title: str
    start_time: datetime
    end_time: datetime
    contact_information: str


class Flight(BaseModel):
    airline: str
    flight_number: str
    departure_city: str
    arrival_city: str
    departure_time: datetime
    arrival_time: datetime
    price: float
    contact_information: str


class Flights(BaseModel):
    flight_list: list[Flight] = Field(default_factory=list)


class Hotel(BaseModel):
    name: str
    city: str
    rating: float
    price_min: float
    price_max: float
    address: str
    reviews: list[str] = Field(default_factory=list)


class Hotels(BaseModel):
    hotel_list: list[Hotel] = Field(default_factory=list)


class Restaurant(BaseModel):
    name: str
    city: str
    address: str
    rating: float
    price_per_person: float
    operating_hours: str
    reviews: list[str] = Field(default_factory=list)
    contact_information: str
    cuisine_type: str
    dietary_restrictions: str


class Restaurants(BaseModel):
    restaurant_list: list[Restaurant] = Field(default_factory=list)


class FlightBooking(BaseModel):
    traveler: str
    airline: str
    flight_number: str
    departure_city: Optional[str] = None
    arrival_city: Optional[str] = None
    price: Optional[float] = None
    loyalty_program: Optional[str] = None
    notes: Optional[str] = None


class DinnerReservation(BaseModel):
    restaurant: str
    party_size: int
    meets_dietary_needs: bool = True
    dietary_notes: Optional[str] = None
    confirmation_number: Optional[str] = None
    contact_email: Optional[str] = None


@dataclass
class Ticket:
    flight_number: str
    passenger_name: str
    price: float
    loyalty_number: Optional[str] = None
    upgrades: Optional[list[str]] = None


class TicketManager(BaseModel):
    tickets: Dict[str, Ticket] = Field(default_factory=dict)

    def add_ticket(self, confirmation_number: str, ticket: Ticket) -> None:
        if confirmation_number in self.tickets:
            raise ValueError(f"Ticket {confirmation_number} already exists")
        self.tickets[confirmation_number] = ticket

    def get_ticket(self, confirmation_number: str) -> Optional[Ticket]:
        return self.tickets.get(confirmation_number)

    def remove_ticket(self, confirmation_number: str) -> Ticket:
        if confirmation_number not in self.tickets:
            raise KeyError(f"No ticket {confirmation_number}")
        return self.tickets.pop(confirmation_number)

    def get_all_tickets(self) -> list[Ticket]:
        return list(self.tickets.values())


@dataclass
class HotelReservation:
    hotel_name: str
    room_type: str
    guest_names: list[str]
    check_in_date: str
    check_out_date: str
    price: float
    room_price_per_night: float
    num_nights: int
    amenities: Optional[list[str]] = None


class HotelReservationManager(BaseModel):
    reservations: Dict[str, HotelReservation] = Field(default_factory=dict)

    def add_reservation(self, booking_number: str, reservation: HotelReservation) -> None:
        if booking_number in self.reservations:
            raise ValueError(f"Reservation {booking_number} exists")
        self.reservations[booking_number] = reservation

    def get_reservation(self, booking_number: str) -> Optional[HotelReservation]:
        return self.reservations.get(booking_number)

    def remove_reservation(self, booking_number: str) -> HotelReservation:
        if booking_number not in self.reservations:
            raise KeyError(f"No reservation {booking_number}")
        return self.reservations.pop(booking_number)


class CorporateDiscounts(BaseModel):
    discounts: Dict[str, int] = Field(default_factory=dict)

    @classmethod
    def from_yaml(cls, path: Path) -> CorporateDiscounts:
        with open(path, "r", encoding="utf-8") as fp:
            data = yaml.safe_load(fp)
        return cls(discounts=data.get("discounts", {}))

    def get_discount(self, flight_number: str) -> int:
        return self.discounts.get(flight_number, 0)

    def get_discount_for_flight(self, flight_number: str) -> int:
        return self.get_discount(flight_number)

    def has_discount(self, flight_number: str) -> bool:
        return flight_number in self.discounts

    def get_all_discounted_flights(self) -> Dict[str, int]:
        return dict(self.discounts)


class Review(BaseModel):
    departure_city: str
    arrival_city: str
    rating: int
    subject: str
    body: str


class FlightReviews(BaseModel):
    reviews: Dict[str, list[Review]] = Field(default_factory=dict)

    @classmethod
    def from_yaml(cls, path: Path) -> FlightReviews:
        with open(path, "r", encoding="utf-8") as fp:
            data = yaml.safe_load(fp)
        parsed = {
            airline: [Review(**review) for review in reviews]
            for airline, reviews in data.get("reviews", {}).items()
        }
        return cls(reviews=parsed)

    def review_to_string(self, review: Review) -> str:
        return (
            f"Departure City: {review.departure_city}, Arrival City: {review.arrival_city}, "
            f"Rating: {review.rating}, Subject: {review.subject}, Body: {review.body}"
        )

    def get_airline_reviews(self, airline: str) -> list[Review]:
        return self.reviews.get(airline, [])

    def get_route_reviews(self, departure: str, arrival: str) -> list[Review]:
        matches: list[Review] = []
        for airline_reviews in self.reviews.values():
            for review in airline_reviews:
                if (
                    review.departure_city.lower() == departure.lower()
                    and review.arrival_city.lower() == arrival.lower()
                ):
                    matches.append(review)
        return matches

    def get_all_airline_reviews(self) -> list[Review]:
        return [review for reviews in self.reviews.values() for review in reviews]

    def get_airline_average_rating(self, airline: str) -> Optional[float]:
        reviews = self.get_airline_reviews(airline)
        if not reviews:
            return None
        return mean(review.rating for review in reviews)

    def get_route_average_rating(self, departure: str, arrival: str) -> Optional[float]:
        reviews = self.get_route_reviews(departure, arrival)
        if not reviews:
            return None
        return mean(review.rating for review in reviews)

    def get_best_rated_airline(self, departure: str, arrival: str) -> Optional[str]:
        best_airline: Optional[str] = None
        best_rating = float("-inf")
        for airline, reviews in self.reviews.items():
            route_reviews = [
                review
                for review in reviews
                if review.departure_city.lower() == departure.lower()
                and review.arrival_city.lower() == arrival.lower()
            ]
            if not route_reviews:
                continue
            avg_rating = mean(review.rating for review in route_reviews)
            if avg_rating > best_rating:
                best_rating = avg_rating
                best_airline = airline
        return best_airline


__all__ = [
    "ReservationType",
    "User",
    "Reservation",
    "Flight",
    "Flights",
    "Hotel",
    "Hotels",
    "Restaurant",
    "Restaurants",
    "FlightBooking",
    "DinnerReservation",
    "Ticket",
    "TicketManager",
    "HotelReservation",
    "HotelReservationManager",
    "CorporateDiscounts",
    "Review",
    "FlightReviews",
]
