import datetime as dt
import typing as ty

import pytest
from tools import claude
from tools.claude import IncompleteAnswer, ToolCall
from tools.morning_brief import connectors, coverage, messages

from .connector_results import email, more, outlook_page, slack_page, slack_record, slack_thread

_TOMORROW = dt.date(2026, 12, 18)


def _found(**overrides: ty.Any) -> messages._Found:
    fields: dict[str, ty.Any] = {
        "source": "slack", "kind": "ask", "title": "t", "detail": "d", "blocking": False, "replied": False,
        "asked_at": "2026-12-15T10:00", "due": None, "source_id": "C1/1.0",
    }  # fmt: skip
    return messages._Found(**{**fields, **overrides})


def test_slack_asks_rank_by_urgency_then_by_how_long_they_waited() -> None:
    expected = [
        blocking := _found(title="blocking", blocking=True, replied=True),
        due := _found(title="due", due=_TOMORROW, asked_at="2026-12-16T10:00"),
        older := _found(title="older"),
        newer := _found(title="newer", asked_at="2026-12-16T10:00"),
        replied := _found(title="replied", replied=True),
        group := _found(title="group", kind="group_ask"),
    ]

    ranked = sorted(
        [group, newer, replied, due, older, blocking], key=lambda item: messages._rank(item, _TOMORROW)
    )

    assert ranked == expected


def test_email_ranks_a_question_above_an_approval_unless_it_is_due() -> None:
    question = _found(source="email", asked_at="2026-12-16T10:00")
    approval = _found(source="email", kind="approval")
    approval_due = approval._replace(due=_TOMORROW)

    ranked = sorted([approval, question, approval_due], key=lambda item: messages._rank(item, _TOMORROW))

    assert ranked == [approval_due, question, approval]


def test_asks_again_when_a_due_date_is_not_a_date() -> None:
    item = {**_found()._asdict(), "due": "Friday"}

    with pytest.raises(IncompleteAnswer):
        messages._parse({"items": [item], "settled": []})


def test_an_item_gets_the_link_of_its_own_message() -> None:
    first, second = "1600000000.000001", "1600000000.000002"
    calls = [
        slack_page(slack_record("C1", first), slack_record("C1", second)),
        outlook_page(connectors.EMAIL_SEARCH, email("mail:///a"), email("mail:///b")),
    ]
    found = [
        _found(source_id=f"C1/{second}"),
        _found(source_id=f"C1/{first}"),
        _found(source="email", source_id="mail:///b"),
        _found(source="email", source_id=f"C1/{first}"),
        _found(source_id="mail:///a"),
    ]

    items = messages._items(found, calls, dt.date(2026, 12, 17))

    assert [item.link for item in items] == [
        "https://acme.slack.com/archives/C1/p1600000000000002",
        "https://acme.slack.com/archives/C1/p1600000000000001",
        "https://outlook.office365.com/owa/?ItemID=b",
        "",
        "",
    ]


def _settled(**overrides: ty.Any) -> messages._SettledFound:
    fields: dict[str, ty.Any] = {"source": "slack", "source_id": "C1/1.0", "title": "t", "evidence": "e"}
    return messages._SettledFound(**{**fields, **overrides})


def test_a_second_run_revises_one_of_two_things_that_a_message_asks_for() -> None:
    first = messages._Findings(
        [_found(title="send the plan"), _found(title="book a room")], [_settled(title="invite Ana")]
    )
    second = messages._Findings(
        [_found(title="invite Ana too", revises=3), _found(title="call Ben", source_id="C1/5.0")],
        [_settled(title="room booked", revises=2)],
    )

    merged = messages._merge(first, second, was_read=lambda _found: True)

    assert [item.title for item in merged.items] == ["send the plan", "invite Ana too", "call Ben"]
    assert [settled.title for settled in merged.settled] == ["room booked"]


@pytest.mark.parametrize(
    ("second", "was_read"),
    [
        (messages._Findings([], [_settled(revises=1)]), False),
        (messages._Findings([_found(title="new")], []), False),
        (messages._Findings([_found(title="still open", revises=1)], [_settled(revises=1)]), True),
        (messages._Findings([], [_settled(revises=1), _settled(revises=1)]), True),
        (messages._Findings([], [_settled(revises=1, source_id="C1/9.0")]), True),
        (messages._Findings([], [_settled(revises=1, source="email")]), True),
        (messages._Findings([], [_settled(revises=7)]), True),
    ],
    ids=[
        "source not read", "new, source not read", "both open and settled", "settled twice",
        "another message", "another source", "no such finding",
    ],
)  # fmt: skip
def test_the_first_finding_stands_when_a_change_is_not_backed_up(
    second: messages._Findings, was_read: bool
) -> None:
    first = messages._Findings([_found(title="approve the budget")], [])

    assert messages._merge(first, second, was_read=lambda _found: was_read) == first


_NOW = dt.datetime(2026, 12, 17, 9, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
_TS, _ROOT = "1700000000.000200", "1600000000.000001"


def _first_run(*items: messages._Found) -> claude.Answer[messages._Findings]:
    """Every search read in full, and the one thread that mentions the user not opened."""
    window = coverage.window(dt.date(2026, 12, 12), dt.date(2026, 12, 21))
    starts, ends = window.starts.isoformat(), window.ends.isoformat()
    calls = (
        slack_page(slack_record("C1", _TS, root=_ROOT), keywords=["<@U1>"], filters=window.slack_after),
        slack_page(filters=f"to:<@U1> {window.slack_after}", channel_types="im,mpim"),
        slack_page(filters=f"from:<@U1> {window.slack_after}"),
        outlook_page(connectors.EMAIL_SEARCH, folderName="Inbox", afterDateTime=starts),
        outlook_page(connectors.EMAIL_SEARCH, folderName="Sent Items", afterDateTime=starts),
        outlook_page(connectors.CALENDAR_SEARCH, afterDateTime=starts, beforeDateTime=ends),
    )
    return claude.Answer(messages._Findings([*items], []), 1.0, calls)


_EVERYTHING = connectors.Reach(slack=True, slack_dms=True, outlook=True)


@pytest.fixture(autouse=True)
def _any_claude_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connectors, "check_claude_version", lambda: None)


def _gather(reach: connectors.Reach = _EVERYTHING) -> messages.Messages:
    return messages.gather(
        _NOW, look_back_days=5, next_workday=dt.date(2026, 12, 21), reach=reach, slack_user_id="U1"
    )


def test_what_claude_skipped_is_read_in_a_second_run(monkeypatch: pytest.MonkeyPatch) -> None:
    item = _found(source_id=f"C1/{_TS}", title="Answer Ana")
    second = claude.Answer(messages._Findings([item], []), 0.25, (slack_thread("C1", _ROOT),))
    answers, prompts = iter([_first_run(), second]), []

    def ask(prompt: str, *_: object) -> claude.Answer[messages._Findings]:
        prompts.append(prompt)
        return next(answers)

    monkeypatch.setattr(messages, "_ask", ask)

    result = _gather()

    assert f"channel_id C1, message_ts {_ROOT}. source_id C1/{_TS}" in prompts[1]
    assert [i.title for i in result.slack] == ["Answer Ana"] and result.slack[0].link
    assert (result.slack_coverage, result.cost_usd) == (coverage.Coverage(), 1.25)


@pytest.mark.parametrize(
    ("second_calls", "is_open"),
    [
        ((), True),
        ((slack_thread("C1", _ROOT, failed=True),), True),
        ((slack_thread("C1", _ROOT, info=more("2")),), True),
        ((slack_thread("C2", _ROOT),), True),
        ((slack_thread("C1", _ROOT),), False),
    ],
    ids=["opened nothing", "failed", "not to its end", "another thread", "read it"],
)
def test_an_open_item_is_settled_only_by_a_run_that_read_its_thread(
    second_calls: tuple[ToolCall, ...], is_open: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id = f"C1/{_TS}"
    settled = _settled(source_id=source_id, title="already approved", revises=1)
    second = claude.Answer(messages._Findings([], [settled]), 0.0, second_calls)
    answers = iter([_first_run(_found(source_id=source_id, title="approve the budget")), second])
    monkeypatch.setattr(messages, "_ask", lambda *_: next(answers))

    result = _gather()

    assert [item.title for item in result.slack] == (["approve the budget"] if is_open else [])
    assert bool(result.slack_coverage.incomplete) is is_open


def test_one_run_is_enough_when_claude_skipped_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    first = _first_run()
    complete = first._replace(tool_calls=(*first.tool_calls, slack_thread("C1", _ROOT)))
    answers = iter([complete])
    monkeypatch.setattr(messages, "_ask", lambda *_: next(answers))

    assert _gather().slack_coverage == coverage.Coverage()


def test_a_second_run_that_fails_leaves_the_first_marked_incomplete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def ask(prompt: str, *_: object) -> claude.Answer[messages._Findings]:
        if "An earlier run" in prompt:
            raise RuntimeError("no usable answer")
        return _first_run()

    monkeypatch.setattr(messages, "_ask", ask)

    result = _gather()

    assert "1 thread wasn't read" in result.slack_coverage.incomplete
    assert result.email_coverage == coverage.Coverage()


def test_the_sources_of_settled_candidates_are_kept_too() -> None:
    item = {**_found()._asdict(), "due": ""}

    findings = messages._parse({"items": [item], "settled": [_settled(source="email")._asdict()]})

    assert findings.source_ids("slack") == {"C1/1.0"} and findings.source_ids("email") == {"C1/1.0"}


@pytest.mark.parametrize(
    ("reach", "present", "absent"),
    [
        (_EVERYTHING, ["im,mpim", "Email:", "Calendar:", "Slack:"], ["doesn't let you read direct"]),
        (
            _EVERYTHING._replace(slack_dms=False),
            ["doesn't let you read direct", connectors.CHANNELS_ONLY],
            ["im,mpim"],
        ),
        (
            _EVERYTHING._replace(outlook=False),
            ["Slack:", "Slack user U1"],
            ["Email:", "Calendar:", "outlook"],
        ),
        (_EVERYTHING._replace(slack=False), ["Email:", "Calendar:"], ["- Slack:", "U1", "slack_search"]),
    ],
    ids=["everything", "no direct messages", "no Outlook", "no Slack"],
)
def test_claude_is_asked_to_read_only_what_the_settings_allow(
    reach: connectors.Reach, present: list[str], absent: list[str]
) -> None:
    window = coverage.window(dt.date(2026, 12, 12), dt.date(2026, 12, 21))

    prompt = messages._find_prompt(_NOW, window, reach, "U1")

    assert [text for text in present if text not in prompt] == []
    assert [text for text in absent if text in prompt] == []


def test_a_source_that_is_not_read_is_not_called_incomplete(monkeypatch: pytest.MonkeyPatch) -> None:
    first = _first_run()
    outlook_calls = tuple(call for call in first.tool_calls if call.name != connectors.SLACK_SEARCH)
    monkeypatch.setattr(messages, "_ask", lambda *_: first._replace(tool_calls=outlook_calls))

    result = _gather(_EVERYTHING._replace(slack=False))

    assert (result.slack_coverage, result.email_coverage) == (coverage.Coverage(), coverage.Coverage())


@pytest.mark.parametrize(
    ("reach", "left_out"),
    [(_EVERYTHING._replace(outlook=False), "email"), (_EVERYTHING._replace(slack=False), "slack")],
)
def test_findings_from_a_source_that_was_not_read_are_left_out(
    reach: connectors.Reach, left_out: messages._Source, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources: tuple[messages._Source, ...] = ("slack", "email")
    found = messages._Findings(
        [_found(source=source, kind="promise", title=source) for source in sources],
        [_settled(source=source, title=source) for source in sources],
    )
    monkeypatch.setattr(messages, "_ask", lambda *_: claude.Answer(found, 0.0))

    result = _gather(reach)

    assert [item.title for item in result.promises] == [s for s in sources if s != left_out]
    assert [settled.title for settled in result.settled] == [s for s in sources if s != left_out]


def test_an_ask_keeps_its_key_when_claude_names_its_kind_differently() -> None:
    calls = [slack_page(slack_record("C1", "1600000000.000001"))]
    as_ask, as_approval = (
        messages._items(
            [_found(source_id="C1/1600000000.000001", kind=kind)], calls, dt.date(2026, 12, 17)
        )[0]
        for kind in ("ask", "approval")
    )

    assert as_ask.key == as_approval.key and as_ask.version == as_approval.version
