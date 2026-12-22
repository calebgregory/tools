import datetime as dt
import typing as ty

import pytest

from tools.slack import api
from tools.slack.threads import (
    user_name,
    channel_roots,
    thread,
    Slack,
    ThreadRef,
    _is_public_match,
    _is_readable,
    _plain,
    _ref_from_permalink,
)


@pytest.mark.parametrize(
    "permalink, expected_root",
    [
        ("https://acme.slack.com/archives/C1/p1000000002000000", "1000000002.000000"),
        (
            "https://acme.slack.com/archives/C1/p1000000002000000?thread_ts=1000000001.000000&cid=C1",
            "1000000001.000000",
        ),
    ],
)
def test_a_search_match_names_its_thread(permalink: str, expected_root: str) -> None:
    assert _ref_from_permalink("C1", "1000000002.000000", permalink) == ThreadRef("C1", expected_root)


def test_plain_text_shows_names_links_and_characters_as_a_reader_sees_them() -> None:
    text = "<@U1> see <https://x.test/a|the doc> in <#C1|data> &amp; tell <!here>"

    assert (
        _plain(text, {"U1": "Ana"}.__getitem__)
        == "@Ana see the doc (https://x.test/a) in #data & tell @here"
    )


@pytest.mark.parametrize("flag", ["is_private", "is_im", "is_mpim", "is_group"])
def test_private_conversations_are_not_public_matches(flag: str) -> None:
    assert not _is_public_match({"id": "C1", flag: True})


def test_a_reply_also_sent_to_the_channel_stands_for_its_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    history = [
        {"ts": "1000000003.000000"},
        {"ts": "1000000002.000000", "thread_ts": "1000000001.000000", "subtype": "thread_broadcast"},
        {"ts": "1000000004.000000", "subtype": "channel_join"},
    ]
    monkeypatch.setattr(api, "call", lambda *_args, **_params: {"ok": True, "messages": history})
    slack = Slack(api.Session(api_url="https://acme.slack.com/", user_id="U1", token="", cookie=""))

    roots = channel_roots(slack, "C1", dt.datetime(2001, 9, 9).astimezone())

    assert roots == {ThreadRef("C1", "1000000003.000000"), ThreadRef("C1", "1000000001.000000")}


_PUBLIC: ty.Final = {"is_channel": True, "is_member": True, "is_private": False}


def test_a_public_channel_the_user_is_in_is_readable() -> None:
    assert _is_readable({**_PUBLIC, "is_im": False, "is_mpim": False, "is_group": False})


@pytest.mark.parametrize(
    "channel",
    [
        {},
        {"is_channel": True, "is_member": True},
        {**_PUBLIC, "is_member": False},
        {**_PUBLIC, "is_private": True},
        {**_PUBLIC, "is_group": True},
        {**_PUBLIC, "is_im": True},
        {**_PUBLIC, "is_mpim": True},
    ],
    ids=["nothing said", "privacy not said", "not in it", "private", "group", "dm", "group dm"],
)
def test_anything_less_certain_is_not_readable(channel: dict[str, bool]) -> None:
    assert not _is_readable(channel)


def test_a_thread_outside_readable_channels_is_never_fetched(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []

    def call(_session: api.Session, method: str, **_params: str) -> dict[str, ty.Any]:
        called.append(method)
        return {"channel": {"name": "secret", "is_channel": True, "is_member": True, "is_private": True}}

    monkeypatch.setattr(api, "call", call)
    slack = Slack(api.Session(api_url="https://acme.slack.com/", user_id="U1", token="", cookie=""))

    with pytest.raises(ValueError, match="C1"):
        thread(slack, ThreadRef("C1", "1000000001.000000"))

    assert called == ["conversations.info"]


def test_a_name_slack_wont_give_stays_the_id_for_the_whole_run(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[dict[str, ty.Any] | Exception] = [
        api.SlackError("users.info", "ratelimited"),
        {"ok": True, "user": {"profile": {"display_name": "Ana"}}},
    ]

    def call(*_args: object, **_params: str) -> dict[str, ty.Any]:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(api, "call", call)
    slack = Slack(api.Session(api_url="https://acme.slack.com/", user_id="U1", token="", cookie=""))

    names = [user_name(slack, "U2"), user_name(slack, "U2")]

    assert names == ["U2", "U2"]
