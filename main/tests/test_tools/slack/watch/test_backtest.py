import datetime as dt
import typing as ty
from pathlib import Path

import pytest

from tools import claude
from tools.slack import api
from tools.slack import threads as slack_threads
from tools.slack.threads import Channel, Message, Thread, ThreadRef
from tools.slack.watch import judge, judging, store
from tools.slack.watch.backtest import Discovery, SearchCheck, _check_search
from tools.slack.watch.topics import TopicsNote

_AT = dt.datetime(2026, 12, 7, 12, tzinfo=dt.UTC)


def _thread(*timestamps: str, channel_id: str = "C1") -> Thread:
    messages = tuple(Message(ts, "U1", "Ana", "text") for ts in timestamps)
    return Thread(ThreadRef(channel_id, timestamps[0]), "data", "", messages)


def test_a_reply_that_search_left_out_is_counted() -> None:
    root, reply = (f"{(_AT + dt.timedelta(minutes=n)).timestamp():.6f}" for n in (1, 2))
    long_ago = f"{(_AT - dt.timedelta(days=9)).timestamp():.6f}"
    discovery = Discovery(refs=frozenset(), n_channels=1, found_by_search=frozenset({("C1", root)}))

    check = _check_search(
        discovery, [_thread(root, reply), _thread(long_ago)], since=_AT, until=_AT + dt.timedelta(hours=1)
    )

    assert check == SearchCheck(n_read_directly=2, n_missed=1)


def test_a_channel_that_turned_private_while_we_read_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        slack_threads,
        "channel_now",
        lambda _slack, channel_id: Channel(channel_id, "data", channel_id == "C1"),
    )
    public, turned_private = _thread("1000000001.000000"), _thread("1000000001.000000", channel_id="C2")

    kept = judging.still_readable(slack_threads.Slack(ty.cast(api.Session, None)), [public, turned_private])

    assert kept == [public]


def test_a_lowered_verdict_keeps_the_first_readers_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    threads = [_thread("1000000001.000000"), _thread("1000000002.000000"), _thread("1000000003.000000")]
    raised = judge.Verdict("speak_into", "Boats", 80, "first says yes", "1000000001.000000")
    skipped = judge.Verdict("skip", "none", 0, "nothing here", "")
    confirmed = judge.Verdict("speak_into", "Boats", 85, "second agrees", "1000000002.000000")
    lowered = judge.Verdict("know_about", "Boats", 50, "already answered", "")
    by_reader = {"first": [raised, raised, skipped], "second": [lowered, confirmed]}
    monkeypatch.setattr(judge, "judge", lambda *args: claude.Answer(by_reader[args[-1]], 0.5))
    cache = store.open_cache(tmp_path / "v.sqlite", "a")

    batch = judging.judge_batch(threads, _AT, TopicsNote("", {"Boats": "owner"}), "Sam", cache)

    expected = [lowered._replace(lowered_why="first says yes"), confirmed, skipped]
    assert batch.verdicts == expected
    assert batch.cost_usd == 1.0
    assert [store.get(cache, thread) for thread in threads] == expected
