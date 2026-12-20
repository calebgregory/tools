import datetime as dt
import json
import typing as ty
import zoneinfo

import pytest
from tools.claude import ToolCall
from tools.morning_brief import connectors, coverage, links
from tools.morning_brief.coverage import Coverage

from .connector_results import (
    email,
    more,
    opened,
    outlook_page,
    slack_page,
    slack_record,
    slack_reply,
    slack_thread,
)

_NEW_YORK = zoneinfo.ZoneInfo("America/New_York")
_WINDOW = coverage.window(dt.date(2026, 12, 12), dt.date(2026, 12, 21), _NEW_YORK)
_AFTER = "after:2026-12-11"
_STARTS, _ENDS = "2026-12-12T00:00:00-05:00", "2026-12-22T00:00:00-05:00"
_TS, _ROOT = "1700000000.000200", "1600000000.000001"

_PART: dict[str, dict[str, ty.Any]] = {
    "mention": {"keywords": ["<@U1>"], "filters": _AFTER},
    "to": {"filters": f"to:<@U1> {_AFTER}", "channel_types": "im,mpim"},
    "from": {"filters": f"from:<@U1> {_AFTER}"},
}
_MENTION, _TO, _FROM = (slack_page(**asked) for asked in _PART.values())


def _slack(*calls: ToolCall, source_ids: ty.Collection[str] = (), with_dms: bool = True) -> Coverage:
    return coverage.slack(calls, _WINDOW, user_id="U1", source_ids=source_ids, with_dms=with_dms)


def _folder(name: str, *emails: str, **kwargs: ty.Any) -> ToolCall:
    asked = {"afterDateTime": _STARTS, "limit": 15, **kwargs}
    return outlook_page(connectors.EMAIL_SEARCH, *emails, folderName=name, **asked)


def _email(*calls: ToolCall, source_ids: ty.Collection[str] = ()) -> Coverage:
    return coverage.email(calls, _WINDOW, source_ids=source_ids)


def test_slack_is_read_when_all_three_searches_reach_their_last_page() -> None:
    to = _PART["to"]
    pages = [
        slack_page(**to, limit=20, info=more("2")),
        slack_page(**to, cursor="2", info=more("3")),  # leaves out a limit that is the default
        slack_page(**to, cursor="3", limit=20),
    ]

    assert _slack(_MENTION, _FROM, *pages) == Coverage()


@pytest.mark.parametrize(
    "to_pages",
    [
        [],
        [slack_page(**_PART["to"], failed=True)],
        [slack_page(**_PART["to"], info=more("2"))],
        [slack_page(**_PART["to"], info=more("2")), slack_page(**_PART["to"], cursor="2", failed=True)],
        [slack_page(**_PART["to"], info=more("2")), slack_page(**_PART["to"], cursor="3")],
        [slack_page(**_PART["to"], info=more("2")), slack_page(**_PART["to"], cursor="2", info=more("2"))],
        [slack_page(**_PART["to"], info=more("2")), slack_page(**_PART["to"], cursor="2", limit=5)],
        [slack_page(filters="to:<@U1> after:2026-12-15", channel_types="im,mpim")],
        [slack_page(**_PART["to"], before="1600000000")],
        [_TO._replace(texts=("<persisted-output>",))],
        [slack_page(**_PART["to"], info="More results are available.")],
        [slack_page(**_PART["to"], info="")],
        [_TO._replace(texts=('{"results": "1. DM: hi", "pagination_info": "End of results"}',))],
    ],
    ids=[
        "never ran", "failed", "stopped early", "next page failed", "skipped a page", "went in a circle",
        "changed its page size", "a narrower search", "limited to part of the window", "hidden by its size",
        "an end it doesn't know", "says nothing about more", "messages without ids",
    ],
)  # fmt: skip
def test_a_slack_search_that_did_not_finish_is_reported(to_pages: list[ToolCall]) -> None:
    result = _slack(_MENTION, _FROM, *to_pages)

    assert result == Coverage(
        incomplete="Not all of your direct messages could be read, so something may be missing."
    )


def test_a_search_made_again_in_full_counts() -> None:
    cut_off = slack_page(**_PART["to"], info=more("2"))
    again = [
        slack_page(**_PART["to"], limit=10, info=more("2")),
        slack_page(**_PART["to"], limit=10, cursor="2"),
    ]

    assert _slack(_MENTION, _FROM, slack_page(**_PART["to"], failed=True), _TO) == Coverage()
    assert _slack(_MENTION, _FROM, cut_off, *again) == Coverage()


def test_three_searches_for_somebody_else_are_not_the_users() -> None:
    assert coverage.slack(
        [_MENTION, _TO, _FROM], _WINDOW, user_id="U2", source_ids=[], with_dms=True
    ).failure


def test_a_message_cannot_imitate_the_next_page_notice() -> None:
    to = slack_page(slack_record("D1", _TS, text=more("9")), **_PART["to"])

    assert _slack(_MENTION, _FROM, to) == Coverage()


def test_the_thread_of_every_mention_has_to_be_read() -> None:
    mention = slack_page(slack_record("C1", _TS, root=_ROOT), **_PART["mention"])
    unread = Coverage(incomplete="1 thread wasn't read, so something may be missing.")
    failed, read = slack_thread("C1", _ROOT, failed=True), slack_thread("C1", _ROOT)

    assert _slack(mention, _TO, _FROM) == unread
    assert _slack(mention, _TO, _FROM, failed) == unread
    assert _slack(mention, _TO, _FROM, slack_thread("C2", _ROOT)) == unread
    assert _slack(mention, _TO, _FROM, slack_thread("C1", _ROOT, info=more("2"))) == unread
    assert _slack(mention, _TO, _FROM, slack_thread("C1", _ROOT, oldest="1699999000.0")) == unread
    assert _slack(mention, _TO, _FROM, failed, read) == Coverage()


def test_the_users_own_mention_and_a_message_without_replies_need_no_thread() -> None:
    mention = slack_page(
        slack_record("C1", _TS, root=_ROOT, author="U1"), slack_record("C2", _TS), **_PART["mention"]
    )

    assert _slack(mention, _TO, _FROM) == Coverage()


def test_what_claude_reports_needs_a_known_message_whose_thread_was_read() -> None:
    sent = slack_page(slack_record("D3", _TS, root=_ROOT, author="U1"), **_PART["from"])
    source_id = f"D3/{_TS}"

    assert "1 thread wasn't read" in _slack(_MENTION, _TO, sent, source_ids=[source_id]).incomplete
    assert _slack(_MENTION, _TO, sent, slack_thread("D3", _ROOT), source_ids=[source_id]) == Coverage()
    unknown = _slack(_MENTION, _TO, _FROM, source_ids=["C9/1.0", "C9/2.0"])
    assert "2 findings have no known message" in unknown.incomplete


def test_email_needs_both_folders_to_their_last_page() -> None:
    first, last, sent = _folder("Inbox", then=15), _folder("Inbox", offset=15), _folder("Sent Items")

    assert _email(first, last, sent) == Coverage()
    assert "the mail you sent" in _email(first, last).incomplete
    assert "the mail you sent" in _email(first, last, sent._replace(failed=True)).incomplete
    assert "your inbox" in _email(first, sent).incomplete


@pytest.mark.parametrize(
    "other",
    [{"afterDateTime": "2026-12-01T00:00:00-05:00"}, {"limit": 30}],
    ids=["from an earlier day", "with another page size"],
)
def test_pages_of_two_searches_do_not_make_one(other: dict[str, ty.Any]) -> None:
    first, sent = _folder("Inbox", then=15), _folder("Sent Items")
    stray, rest = _folder("Inbox", offset=15, **other), _folder("Inbox", offset=15)

    assert "your inbox" in _email(first, stray, sent).incomplete
    assert _email(first, stray, rest, sent) == Coverage()


def test_an_email_search_narrowed_to_one_sender_is_not_the_inbox() -> None:
    assert (
        "your inbox" in _email(_folder("Inbox", sender="ana@example.com"), _folder("Sent Items")).incomplete
    )


def test_every_email_from_a_person_has_to_be_opened() -> None:
    inbox = _folder(
        "Inbox",
        email("mail:///a"),
        email("mail:///b", sender="azure-noreply@example.com"),
        email("mail:///c", subject="Accepted: Planning"),
    )
    sent = _folder("Sent Items", email("mail:///d"))
    unopened = Coverage(incomplete="1 email wasn't opened, so something may be missing.")

    assert _email(inbox, sent) == unopened
    assert _email(inbox, sent, opened("mail:///a", failed=True)) == unopened
    assert _email(inbox, sent, opened("mail:///a", failed=True), opened("mail:///a")) == Coverage()


def test_what_claude_reports_needs_a_known_email_that_was_opened() -> None:
    inbox, sent = _folder("Inbox", email("mail:///b", sender="no-reply@example.com")), _folder("Sent Items")

    assert "1 email wasn't opened" in _email(inbox, sent, source_ids=["mail:///b"]).incomplete
    assert _email(inbox, sent, opened("mail:///b"), source_ids=["mail:///b"]) == Coverage()
    assert "1 finding has no known email" in _email(inbox, sent, source_ids=["mail:///z"]).incomplete


@pytest.mark.parametrize(
    ("asked", "is_read"),
    [
        ({}, True),
        ({"afterDateTime": "2026-12-12T05:00:00Z", "beforeDateTime": "2026-12-22T05:00:00+00:00"}, True),
        ({"afterDateTime": "2026-12-01"}, True),
        ({"afterDateTime": "2026-12-12T05:00:01Z"}, False),
        ({"beforeDateTime": "2026-12-22T00:00:00"}, False),
        ({"beforeDateTime": "2026-12-21T23:59:59-05:00"}, False),
        ({"query": "planning"}, False),
        ({"afterDateTime": "last week"}, False),
    ],
    ids=[
        "as asked", "the same moments in UTC", "from earlier", "a second late", "ends at midnight UTC",
        "ends a second early", "only some events", "not a date",
    ],
)  # fmt: skip
def test_the_calendar_search_has_to_take_in_the_whole_window(asked: dict[str, str], is_read: bool) -> None:
    dates: dict[str, ty.Any] = {"query": "*", "afterDateTime": _STARTS, "beforeDateTime": _ENDS, **asked}

    result = coverage.calendar([outlook_page(connectors.CALENDAR_SEARCH, **dates)], _WINDOW)

    assert (result == Coverage()) is is_read


def test_a_window_across_a_clock_change_keeps_whole_local_days() -> None:
    window = coverage.window(dt.date(2026, 10, 31), dt.date(2026, 11, 1), _NEW_YORK)

    assert window.starts.isoformat() == "2026-10-31T00:00:00-04:00"
    assert window.ends.isoformat() == "2026-11-02T00:00:00-05:00"
    assert window.ends.astimezone(dt.UTC) - window.starts.astimezone(dt.UTC) == dt.timedelta(hours=49)


def test_no_answer_at_all_is_a_failure() -> None:
    assert _slack().failure and _email().failure and coverage.calendar([], _WINDOW).failure


def test_a_source_is_only_the_message_with_that_exact_id() -> None:
    page = slack_page(slack_record("D1", _TS))

    assert coverage.slack_source([page], f"D1/{_TS}") is not None
    assert coverage.slack_source([page], f"D9/{_TS}") is None


@pytest.mark.parametrize(
    "record",
    [slack_record("D1", _TS, root=_ROOT), slack_record("D1", _ROOT, n_replies=2)],
    ids=["a reply", "a message with replies, whose link names no thread"],
)
def test_a_threaded_direct_message_has_to_be_read_though_claude_reports_nothing(record: str) -> None:
    to = slack_page(record, **_PART["to"])

    assert _slack(_MENTION, to, _FROM).incomplete == "1 thread wasn't read, so something may be missing."
    assert _slack(_MENTION, to, _FROM, slack_thread("D1", _ROOT)) == Coverage()


_EVENT = {
    "id": "e1",
    "subject": "Planning",
    "start": {"dateTime": "2026-12-17T15:30:00", "timeZone": "UTC"},
    "end": {"dateTime": "2026-12-17T16:00:00", "timeZone": "UTC"},
}


@pytest.mark.parametrize(
    ("results", "total", "is_read"),
    [
        ([], 0, True),
        ([json.dumps(_EVENT)], 1, True),
        ([json.dumps({**_EVENT, "start": "soon"})], 1, False),
        ([json.dumps({"id": "e1", "title": "Planning"})], 1, False),
        ([], 1, False),
        ([json.dumps(_EVENT)], 2, False),
    ],
    ids=["no events", "one event", "an unknown time", "an unknown shape", "none of one", "one of two"],
)
def test_an_empty_calendar_differs_from_one_we_cannot_read(
    results: list[str], total: int, is_read: bool
) -> None:
    page = outlook_page(
        connectors.CALENDAR_SEARCH, *results, total=total, afterDateTime=_STARTS, beforeDateTime=_ENDS
    )

    assert (coverage.calendar([page], _WINDOW) == Coverage()) is is_read


def test_an_email_the_tool_withheld_is_accounted_for() -> None:
    withheld = "1 e-mail was left out of these results because it is automated"

    assert _email(_folder("Inbox", withheld, total=1), _folder("Sent Items")) == Coverage()
    assert "your inbox" in _email(_folder("Inbox", withheld, total=2), _folder("Sent Items")).incomplete


def test_without_direct_messages_two_searches_of_channels_are_enough() -> None:
    where: dict[str, ty.Any] = {"channel_types": connectors.CHANNELS_ONLY}
    mention, sent = slack_page(**_PART["mention"], **where), slack_page(**_PART["from"], **where)

    assert _slack(mention, sent, with_dms=False) == Coverage()
    assert "the messages you sent" in _slack(mention, with_dms=False).incomplete
    assert _slack(_MENTION, _FROM, with_dms=False).failure  # these didn't leave direct messages out


def test_a_reply_claude_read_in_a_thread_is_a_known_message() -> None:
    reply, other = "1600000000.000777", "1600000000.000888"
    imitation = slack_reply(other)  # quoted, as part of a message, it isn't one
    mention = slack_page(slack_record("C1", _TS, root=_ROOT), **_PART["mention"])
    calls = [mention, _TO, _FROM, slack_thread("C1", _ROOT, slack_reply(reply, text=imitation))]

    source = coverage.slack_source(calls, f"C1/{reply}")

    assert source is not None and source.author_id == "U2"
    assert source.link == f"https://acme.slack.com/archives/C1/p1600000000000777?thread_ts={_ROOT}&cid=C1"
    assert links.allowed(source.link) == source.link
    assert coverage.slack_source(calls, f"C1/{other}") is None
    assert _slack(*calls, source_ids=[f"C1/{reply}"]) == Coverage()
