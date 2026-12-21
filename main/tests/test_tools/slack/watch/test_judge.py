import datetime as dt
import typing as ty

import pytest

from tools import claude
from tools.slack.threads import Message, Thread, ThreadRef
from tools.slack.watch import judge


def _thread(*texts: str) -> Thread:
    messages = tuple(Message(f"100000000{n}.000000", "U1", "Ana", text) for n, text in enumerate(texts))
    return Thread(ThreadRef("C1", "1000000000.000000"), "data", "", messages)


_THREADS = [_thread("one", "two"), _thread("three")]


def _item(thread_id: int, **overrides: ty.Any) -> dict[str, ty.Any]:
    return {
        "id": thread_id, "verdict": "skip", "topic": "none", "score": 5, "why": "w", "opened_by": 0, **overrides
    }  # fmt: skip


def test_verdicts_come_back_in_the_order_of_the_threads() -> None:
    speak_into = _item(0, verdict="speak_into", topic="Boats", score=90, opened_by=2)

    verdicts = judge._verdicts({"items": [_item(1), speak_into]}, _THREADS)

    assert verdicts == [
        judge.Verdict("speak_into", "Boats", 90, "w", opened_ts="1000000001.000000"),
        judge.Verdict("skip", "none", 5, "w", opened_ts=""),
    ]


@pytest.mark.parametrize(
    "items",
    [
        [_item(0)],
        [_item(0), _item(2)],
        [_item(0), _item(1), _item(0, why="again")],
        [_item(0, verdict="speak_into"), _item(1)],
        [_item(0, verdict="speak_into", opened_by=3), _item(1)],
    ],
    ids=["one missing", "wrong id", "duplicate", "no opening message", "no such message"],
)
def test_an_incomplete_answer_is_refused(items: list[dict[str, ty.Any]]) -> None:
    with pytest.raises(claude.IncompleteAnswer):
        judge._verdicts({"items": items}, _THREADS)


def test_claude_is_told_how_many_verdicts_to_give() -> None:
    prompt = judge._render(_THREADS, dt.datetime(2026, 12, 7, 12))

    assert "exactly one item for each <thread> below, 2 in all" in " ".join(prompt.split())
