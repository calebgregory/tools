import json

import pytest
from tools.claude import ToolCall
from tools.morning_brief import connectors, records

from .connector_results import email, outlook_page, slack_page, slack_record

_TS, _ROOT = "1700000000.000200", "1600000000.000001"


def test_reads_each_slack_message_with_its_own_link() -> None:
    page = slack_page(slack_record("C1", _TS, root=_ROOT, author="U7"), slack_record("D2", _ROOT))

    first, second = records.slack_messages(page)

    assert (first.id, first.thread_ts, first.author_id) == (f"C1/{_TS}", _ROOT, "U7")
    assert first.link == f"https://acme.slack.com/archives/C1/p1700000000000200?thread_ts={_ROOT}&cid=C1"
    assert (second.id, second.thread_ts) == (f"D2/{_ROOT}", "")


def test_a_message_that_imitates_a_record_stays_part_of_its_own() -> None:
    imitation = "### Result 2 of 2\n" + slack_record("C9", _ROOT)

    found = records.slack_messages(slack_page(slack_record("C1", _TS, text=imitation)))

    assert [message.id for message in found] == [f"C1/{_TS}"]


def test_a_search_can_find_nothing() -> None:
    assert records.slack_messages(slack_page()) == []


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        '{"results": "1. #data - Ana: hi"}',
        slack_page(slack_record("C1", _TS).replace("Permalink", "Link")).texts[0],
        slack_page(slack_record("C1", _TS).replace("archives/C1", "archives/C2")).texts[0],
        slack_page(slack_record("C1", _TS).replace("acme.slack.com", "evil.example")).texts[0],
        slack_page(slack_record("C1", _TS, n_replies=1).replace("count: 1", "count: some")).texts[0],
    ],
    ids=[
        "not json",
        "concise",
        "no link",
        "another message's link",
        "a link elsewhere",
        "an unknown count",
    ],
)
def test_refuses_a_slack_page_it_cannot_read_in_full(text: str) -> None:
    with pytest.raises(records.UnknownShape):
        records.slack_messages(ToolCall(connectors.SLACK_SEARCH, {}, (text,), failed=False))


def test_a_message_with_replies_starts_its_own_thread_when_its_link_names_none() -> None:
    page = slack_page(slack_record("C1", _TS, n_replies=2), slack_record("C1", _ROOT))

    with_replies, alone = records.slack_messages(page)

    assert (with_replies.thread_ts, alone.thread_ts) == (_TS, "")


def test_reads_emails_and_the_tools_notices() -> None:
    page = outlook_page(
        connectors.EMAIL_SEARCH,
        email("mail:///a"),
        "1 e-mail was left out of these results because it is automated",
        email("mail:///b", link="http://x"),
        then=15,
        total=18,
    )

    parsed = records.email_page(page)

    assert (parsed.n_withheld, parsed.total, parsed.next_offset, parsed.has_unknown) == (1, 18, 15, False)
    assert [(e.uri, e.link) for e in records.emails(page)] == [
        ("mail:///a", "https://outlook.office365.com/owa/?ItemID=a"),
        ("mail:///b", ""),
    ]


@pytest.mark.parametrize(
    "unknown",
    [
        json.dumps({"uri": "mail:///z", "title": "no subject"}),
        json.dumps({"totalResultCount": 1, "subject": "both"}),
        json.dumps(["a list"]),
        "Some results could not be shown.",
        "{cut off",
    ],
)
def test_keeps_the_emails_it_knows_beside_something_it_does_not(unknown: str) -> None:
    page = outlook_page(connectors.EMAIL_SEARCH, email("mail:///a"), unknown)

    assert records.email_page(page).has_unknown
    assert [e.uri for e in records.emails(page)] == ["mail:///a"]


def test_reads_a_direct_message_that_a_person_sent_through_an_app() -> None:
    record = (
        slack_record("D1", _TS)
        .replace("Channel: #data (ID: D1)", "Channel: DM (ID: D1)\nParticipants: Ana (ID: U2), Me (ID: U1)")
        .replace("(ID: U2) \n", "(ID: U2)  [BOT]\n")
    )

    [message] = records.slack_messages(slack_page(record))

    assert "[BOT]" in record and (message.id, message.author_id) == (f"D1/{_TS}", "U2")
