"""Meetings, read from what the Outlook calendar tool returned rather than from Claude's account of it."""

import datetime as dt
import typing as ty

from tools.claude import ToolCall
from tools.morning_brief import connectors, links, records
from tools.morning_brief.model import Item, Meeting


class Event(ty.NamedTuple):
    id: str
    """Outlook's own."""
    meeting: Meeting
    organized_by_me: bool
    has_others: bool


def _is_attended(event: dict[str, ty.Any]) -> bool:
    return not (
        event.get("isCancelled")
        or event.get("isAllDay")
        or event.get("calendarOwnerResponse") == "declined"
    )


def _has_others(event: dict[str, ty.Any]) -> bool:
    organizer = (event.get("organizer") or "").lower()
    return any(attendee.lower() != organizer for attendee in event.get("attendees") or [])


def events(tool_calls: ty.Iterable[ToolCall]) -> list[Event]:
    """In order of start, without cancelled, declined and all-day events. Times are in this machine's zone."""
    found = [
        data
        for call in tool_calls
        if call.name == connectors.CALENDAR_SEARCH and not call.failed
        for data in records.event_page(call).results
    ]
    event_by_id = {data["id"]: data for data in found if _is_attended(data)}
    return sorted(
        (
            Event(
                data["id"],
                Meeting(
                    data["subject"],
                    records.moment(data["start"]),
                    records.moment(data["end"]),
                    links.outlook(data.get("webLink")),
                ),
                organized_by_me=bool(data.get("isOrganizer")),
                has_others=_has_others(data),
            )
            for data in event_by_id.values()
        ),
        key=lambda event: (event.meeting.start, event.meeting.end),
    )


def meetings_on(day: dt.date, all_events: ty.Iterable[Event]) -> tuple[Meeting, ...]:
    return tuple(event.meeting for event in all_events if event.meeting.start.date() == day)


def to_prepare(day: dt.date, all_events: ty.Iterable[Event]) -> list[Item]:
    """Meetings the user runs on `day`, the next one they work."""
    return [
        Item(
            title=f"Prepare for {event.meeting.title}",
            detail=f"You're running it on {day:%A} at {event.meeting.start:%-I:%M %p}.",
            link=event.meeting.link,
            key=f"prepare:{event.id}",
            version=event.meeting.start.isoformat(),
        )
        for event in all_events
        if event.organized_by_me and event.has_others and event.meeting.start.date() == day
    ]
