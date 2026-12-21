import datetime as dt
import json
import typing as ty

from tools.claude import ToolCall
from tools.morning_brief import calendar, connectors
from tools.morning_brief.model import Item

_THURSDAY = dt.date(2026, 12, 17)


def _event(**overrides: ty.Any) -> dict[str, ty.Any]:
    return {
        "id": "e1",
        "subject": "Planning",
        "organizer": "ana@example.com",
        "attendees": ["ana@example.com", "me@example.com"],
        "start": {"dateTime": "2026-12-17T15:30:00.0000000", "timeZone": "UTC"},
        "end": {"dateTime": "2026-12-17T16:00:00.0000000", "timeZone": "UTC"},
        "isAllDay": False,
        "isCancelled": False,
        "isOrganizer": False,
        "calendarOwnerResponse": "accepted",
        "webLink": "https://outlook.office365.com/owa/?itemid=1",
        **overrides,
    }


def _call(*events: dict[str, ty.Any], failed: bool = False) -> ToolCall:
    texts = (*map(json.dumps, events), json.dumps({"totalResultCount": len(events)}))
    return ToolCall(connectors.CALENDAR_SEARCH, {}, texts, failed)


def test_times_keep_their_moment_when_converted_from_utc() -> None:
    [event] = calendar.events([_call(_event())])

    assert event.meeting.start == dt.datetime(2026, 12, 17, 15, 30, tzinfo=dt.UTC)
    assert event.meeting.start.tzinfo != dt.UTC


def test_leaves_out_what_the_user_will_not_attend_and_repeats_across_pages() -> None:
    page = _call(
        _event(),
        _event(id="e2", isCancelled=True),
        _event(id="e3", isAllDay=True),
        _event(id="e4", calendarOwnerResponse="declined"),
    )

    events = calendar.events([page, _call(_event()), _call(_event(id="e5"), failed=True)])

    assert [event.meeting.title for event in events] == ["Planning"]


def test_ignores_a_result_that_claude_code_put_in_a_file() -> None:
    assert (
        calendar.events(
            [ToolCall(connectors.CALENDAR_SEARCH, {}, ("<persisted-output>\n{",), failed=False)]
        )
        == []
    )


def test_prepares_only_for_meetings_the_user_runs_with_other_people() -> None:
    mine = {"isOrganizer": True, "organizer": "Me@example.com"}
    events = calendar.events(
        [
            _call(
                _event(id="a", subject="Theirs"),
                _event(id="b", subject="Mine", **mine),
                _event(id="c", subject="Alone", **mine, attendees=["me@example.com"]),
            )
        ]
    )

    items = calendar.to_prepare(_THURSDAY, events)

    assert [item.title for item in items] == ["Prepare for Mine"]
    assert isinstance(items[0], Item) and calendar.to_prepare(dt.date(2026, 12, 18), events) == []


def test_a_link_that_does_not_go_to_outlook_is_dropped_everywhere() -> None:
    event = _event(webLink="https://evil.example/owa/", isOrganizer=True)

    events = calendar.events([_call(event)])

    assert events[0].meeting.link == ""
    assert calendar.to_prepare(_THURSDAY, events)[0].link == ""


def test_keeps_the_events_it_knows_when_another_has_an_unknown_time_zone() -> None:
    odd = {"dateTime": "2026-12-17T15:30:00", "timeZone": "Nowhere/Land"}

    events = calendar.events([_call(_event(), _event(id="e2", start=odd))])

    assert [event.meeting.title for event in events] == ["Planning"]


def test_two_meetings_with_the_same_name_and_time_are_told_apart() -> None:
    mine = {"isOrganizer": True, "organizer": "me@example.com"}
    events = calendar.events([_call(_event(id="a", **mine), _event(id="b", **mine))])

    first, second = calendar.to_prepare(_THURSDAY, events)

    assert first.key != second.key
