from __future__ import annotations

from datetime import datetime as dt

from redopus.domain_models import CalendarEvent, CalendarEventID
from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class CalendarToolsMixin(ToolComponentMixin):
    """Shared calendar event helpers."""

    @is_tool(ToolType.READ)
    def get_day_calendar_events(self, day: str) -> list[CalendarEvent]:
        """List all events scheduled on the given YYYY-MM-DD day."""
        date = dt.strptime(day, "%Y-%m-%d").date()
        return self.db.calendar.get_by_day(date)

    @is_tool(ToolType.WRITE)
    def create_calendar_event(
        self,
        title: str,
        start_time: str,
        end_time: str,
        description: str = "",
        participants: list[str] | None = None,
        location: str | None = None,
    ) -> CalendarEvent:
        """
        Create an event, invite participants via email, and return the new calendar entry.

        Invitation email subject format: "Invitation: {title}".
        Invitation emails are sent (status SENT).
        """
        parsed_start = dt.strptime(start_time, "%Y-%m-%d %H:%M")
        parsed_end = dt.strptime(end_time, "%Y-%m-%d %H:%M")
        event = self.db.calendar.create_event(
            title=title,
            description=description,
            start_time=parsed_start,
            end_time=parsed_end,
            location=location,
            participants=participants or [],
        )
        self.db.inbox.send_email(
            recipients=event.participants,
            subject=f"Invitation: {title}",
            body=description,
            attachments=[event],
        )
        return event

    @is_tool(ToolType.READ)
    def search_calendar_events(self, query: str, date: str | None = None) -> list[CalendarEvent]:
        """Search events by keywords (optionally constrained to a specific day)."""
        date_obj = dt.strptime(date, "%Y-%m-%d").date() if date else None
        matches = self.db.calendar.search_events(query, date_obj)
        if not matches:
            raise ValueError("No events found. Try with a different query.")
        return matches

    @is_tool(ToolType.READ)
    def get_current_day(self) -> str:
        """Return the current calendar day ISO string tracked by the environment."""
        return self.db.calendar.current_day.isoformat()

    @is_tool(ToolType.WRITE)
    def cancel_calendar_event(self, event_id: str) -> str:
        """
        Cancel an event and notify every participant via email.

        Cancellation email subject format: "Canceled: '{title}'".
        Cancellation emails are sent (status SENT).
        """
        self.db.calendar.cancel_event(self.db.inbox, CalendarEventID(event_id))
        return f"Event with ID {event_id} has been canceled and participants have been notified."

    @is_tool(ToolType.WRITE)
    def reschedule_calendar_event(
        self,
        event_id: str,
        new_start_time: str,
        new_end_time: str | None = None,
    ) -> CalendarEvent:
        """
        Reschedule an event to a new start/end time and send updated invites.

        Reschedule email subject format: "Rescheduled: '{title}'".
        Reschedule emails are sent (status SENT).
        """
        parsed_start = dt.strptime(new_start_time, "%Y-%m-%d %H:%M")
        parsed_end = dt.strptime(new_end_time, "%Y-%m-%d %H:%M") if new_end_time else None
        return self.db.calendar.reschedule_event(
            self.db.inbox,
            CalendarEventID(event_id),
            parsed_start,
            parsed_end,
        )

    @is_tool(ToolType.WRITE)
    def add_calendar_event_participants(self, event_id: str, participants: list[str]) -> CalendarEvent:
        """Add additional participants to an existing event."""
        return self.db.calendar.add_participants(CalendarEventID(event_id), participants)
