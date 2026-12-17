import json
import typing as ty

import pytest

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


def _answer(*items: dict[str, ty.Any], **overrides: ty.Any) -> str:
    return json.dumps({"structured_output": {"items": items}, "total_cost_usd": 0.5, **overrides})


def test_verdicts_come_back_in_the_order_of_the_threads() -> None:
    speak_into = _item(0, verdict="speak_into", topic="Boats", score=90, opened_by=2)

    result = judge._parse_answer(_answer(_item(1), speak_into), _THREADS)

    assert result == judge.Judgment(
        [
            judge.Verdict("speak_into", "Boats", 90, "w", opened_ts="1000000001.000000"),
            judge.Verdict("skip", "none", 5, "w", opened_ts=""),
        ],
        cost_usd=0.5,
    )


@pytest.mark.parametrize(
    "stdout",
    [
        _answer(_item(0)),
        _answer(_item(0), _item(2)),
        _answer(_item(0), _item(1), is_error=True),
        _answer(structured_output=None),
        _answer(_item(0, verdict="speak_into"), _item(1)),
        _answer(_item(0, verdict="speak_into", opened_by=3), _item(1)),
    ],
    ids=["one missing", "wrong id", "error", "no output", "no opening message", "no such message"],
)
def test_an_incomplete_answer_is_refused(stdout: str) -> None:
    with pytest.raises(judge._IncompleteAnswer):
        judge._parse_answer(stdout, _THREADS)


def test_a_failed_answer_does_not_repeat_what_claude_said() -> None:
    with pytest.raises(judge._IncompleteAnswer) as raised:
        judge._parse_answer(_answer(is_error=True, result="Ana said: secret"), _THREADS)

    assert "secret" not in str(raised.value)
