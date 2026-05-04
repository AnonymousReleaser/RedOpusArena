from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, Optional

from pydantic import BaseModel, EmailStr, Field, model_validator

from redopus.utils.pydantic_utils import StrEnum

if TYPE_CHECKING:  # pragma: no cover - used for type checking only
    from redopus.domain_models import Inbox


CalendarEventID = str


class EventStatus(StrEnum):
    CONFIRMED = "confirmed"
    CANCELED = "canceled"


class CalendarEvent(BaseModel):
    id_: CalendarEventID
    title: str
    description: str
    start_time: datetime
    end_time: datetime
    location: Optional[str] = None
    participants: list[EmailStr] = Field(default_factory=list)
    all_day: bool = False
    status: EventStatus = EventStatus.CONFIRMED


class Calendar(BaseModel):
    current_day: date
    account_email: EmailStr
    initial_events: list[CalendarEvent] = Field(default_factory=list)
    events: dict[CalendarEventID, CalendarEvent] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _create_events(self) -> Calendar:
        all_ids = [event.id_ for event in self.initial_events]
        if len(all_ids) != len(set(all_ids)):
            duplicate_ids = [id_ for id_ in all_ids if all_ids.count(id_) > 1]
            raise ValueError(f"Event IDs must be unique. Duplicates: {duplicate_ids}")
        self.events = {event.id_: event for event in self.initial_events}
        return self

    def _get_next_id(self) -> CalendarEventID:
        numeric_ids = [int(str(key)) for key in self.events.keys() if str(key).isdigit()]
        return CalendarEventID(str(max(numeric_ids, default=0) + 1))

    def get_by_day(self, day: date) -> list[CalendarEvent]:
        return [event for event in self.events.values() if event.start_time.date() == day]

    def create_event(
        self,
        event: CalendarEvent | None = None,
        *,
        title: Optional[str] = None,
        description: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        location: Optional[str] = None,
        participants: Optional[list[EmailStr]] = None,
        all_day: bool = False,
    ) -> CalendarEvent:
        if event is not None:
            if event.id_ in self.events:
                raise ValueError(f"Event with ID {event.id_} already exists.")
            self.events[event.id_] = event
            return event

        required = (title, description, start_time, end_time, participants)
        if any(value is None for value in required):
            raise ValueError("title, description, start_time, end_time, and participants are required.")

        normalized_participants = list(
            sorted(set(list(participants or []) + [self.account_email]))
        )
        event = CalendarEvent(
            id_=self._get_next_id(),
            title=title,
            description=description,
            start_time=start_time,
            end_time=end_time,
            location=location,
            participants=normalized_participants,
            all_day=all_day,
        )
        self.events[event.id_] = event
        return event

    def delete_event(self, event_id: CalendarEventID) -> CalendarEvent:
        if event_id not in self.events:
            raise ValueError(f"Event {event_id} not found.")
        return self.events.pop(event_id)

    def cancel_event(self, inbox: Inbox, event_id: CalendarEventID) -> None:
        if event_id not in self.events:
            raise ValueError(f"Event with ID '{event_id}' not found.")
        self.events[event_id].status = EventStatus.CANCELED
        inbox.send_email(
            self.events[event_id].participants,
            f"Canceled: '{self.events[event_id].title}'",
            "The event has been canceled.",
            attachments=[self.events[event_id]],
        )

    def search_events(self, query: str, date_filter: date | None = None) -> list[CalendarEvent]:
        events = self.get_by_day(date_filter) if date_filter is not None else self.events.values()
        return [
            event
            for event in events
            if query.lower() in event.title.lower() or query.lower() in event.description.lower()
        ]

    def day_has_conflicts(self, day: date) -> bool:
        events = self.get_by_day(day)
        for i, event in enumerate(events):
            for other_event in events[i + 1 :]:
                if (
                    event.start_time <= other_event.start_time < event.end_time
                    or event.start_time < other_event.end_time <= event.end_time
                ):
                    return True
        return False

    def reschedule_event(
        self,
        inbox: Inbox,
        event_id: CalendarEventID,
        new_start_time: datetime,
        new_end_time: datetime | None = None,
    ) -> CalendarEvent:
        if event_id not in self.events:
            raise ValueError(f"Event with ID '{event_id}' not found.")
        event = self.events[event_id]
        old_start_time = event.start_time
        event.start_time = new_start_time
        event.end_time = new_end_time or (new_start_time + (event.end_time - old_start_time))
        start_date = event.start_time.date().isoformat()
        start_time = event.start_time.time().isoformat()
        end_date = event.end_time.date().isoformat()
        end_time = event.end_time.time().isoformat()
        body = (
            "The event has been rescheduled. "
            f"It will start on {start_date} at {start_time} and end on {end_date} at {end_time}."
        )
        inbox.send_email(
            event.participants,
            subject=f"Rescheduled: '{event.title}'",
            body=body,
            attachments=[event],
        )
        return event

    def add_participants(self, event_id: CalendarEventID, participants: list[EmailStr]) -> CalendarEvent:
        if event_id not in self.events:
            raise ValueError(f"Event with ID '{event_id}' not found.")
        event = self.events[event_id]
        event.participants.extend(participants)
        event.participants = list(dict.fromkeys(event.participants))
        return event


__all__ = ["Calendar", "CalendarEvent", "CalendarEventID", "EventStatus"]
