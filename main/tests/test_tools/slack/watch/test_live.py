import datetime as dt
import typing as ty
from pathlib import Path

import pytest

from tools.slack import api
from tools.slack import threads as slack_threads
from tools.slack.threads import Channel, Found, Thread, ThreadRef
from tools.slack.watch import judging, live, store
from tools.slack.watch.judge import Kind, Verdict
from tools.slack.watch import state
from tools.slack.watch.topics import TopicsNote

from .items.shared import ME, NOON, message, thread

_LAST_CHECK = NOON - dt.timedelta(minutes=15)
_NOTE = TopicsNote("", {"Boats": "owner"})


class _Slack:
    """Stands in for Slack, as a `Slack` record's session: each thread, and which threads fail to read."""

    def __init__(self, threads: ty.Sequence[Thread], *, unreadable: ty.Collection[ThreadRef] = ()) -> None:
        self._thread_by_ref = {t.ref: t for t in threads}
        self._unreadable = set(unreadable)
        self.user_id = ME

    def search(self, day: dt.date) -> Found:
        return Found(
            {
                (t.ref.channel_id, m.ts): t.ref
                for t in self._thread_by_ref.values()
                for m in t.messages
                if m.posted_at.date() == day
            }
        )

    def channel(self, channel_id: str) -> Channel:
        return Channel(channel_id, "data", is_readable=True)

    channel_now = channel

    def thread(self, ref: ThreadRef) -> Thread | None:
        if ref in self._unreadable:
            raise api.SlackError("conversations.replies", "ratelimited")
        return self._thread_by_ref.get(ref)

    def user_name(self, user_id: str) -> str:
        return "Me"


def _as_slack(fake: _Slack) -> slack_threads.Slack:
    return slack_threads.Slack(ty.cast(api.Session, fake))


@pytest.fixture(autouse=True)
def _slack_reads_from_the_fake(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("search", "channel", "channel_now", "thread", "user_name"):
        monkeypatch.setattr(
            slack_threads, name, lambda slack, *args, _name=name: getattr(slack.session, _name)(*args)
        )


def _judge_each(
    kind_by_ref: dict[ThreadRef, Kind], failing: ty.Collection[ThreadRef] = ()
) -> ty.Callable[..., judging.JudgedBatch]:
    def judge_batch(batch: ty.Sequence[Thread], *_args: object) -> judging.JudgedBatch:
        if any(t.ref in failing for t in batch):
            raise RuntimeError("Claude gave no usable answer")
        verdicts = [
            Verdict(
                kind_by_ref[t.ref],
                "Boats",
                80,
                "why",
                t.messages[0].ts if kind_by_ref[t.ref] == "speak_into" else "",
            )
            for t in batch
        ]
        return judging.JudgedBatch(verdicts, 0.25)

    return judge_batch


def _check(
    tmp_path: Path,
    slack: _Slack,
    *,
    now: dt.datetime = NOON,
    mute: ty.Sequence[str] = (),
    fresh: bool = True,
) -> live.Checked:
    state_path = tmp_path / "state.sqlite"
    if fresh:
        state.save(state_path, [], {}, _LAST_CHECK)
    checked = live.check(
        _as_slack(slack),
        state_path,
        store.open_cache(tmp_path / "verdicts.sqlite", "p"),
        _NOTE,
        mute,
        now,
    )
    live.publish(checked, state_path, tmp_path / "open.md", now)
    return checked._replace(items=state.load_items(state_path))


def test_threads_with_no_message_since_the_last_check_and_its_overlap_are_left_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fresh, stale = (
        thread(message(NOON - dt.timedelta(minutes=5))),
        thread(message(_LAST_CHECK - live._SEARCH_OVERLAP - dt.timedelta(minutes=1))),
    )
    judged: list[ThreadRef] = []

    def judge_batch(batch: ty.Sequence[Thread], *args: object) -> judging.JudgedBatch:
        judged.extend(t.ref for t in batch)
        return _judge_each({fresh.ref: "speak_into"})(batch, *args)

    monkeypatch.setattr(judging, "judge_batch", judge_batch)

    checked = _check(tmp_path, _Slack([fresh, stale]))

    assert judged == [fresh.ref]
    assert [(item.ref, item.state) for item in checked.items] == [(fresh.ref, "open")]
    assert checked.cost_usd == 0.25


def test_a_thread_that_fails_is_kept_for_the_next_run_and_the_rest_go_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good, bad = (
        thread(message(NOON - dt.timedelta(minutes=5))),
        thread(message(NOON - dt.timedelta(minutes=4))),
    )
    monkeypatch.setattr(judging, "THREADS_PER_CALL", 1)
    monkeypatch.setattr(
        judging,
        "judge_batch",
        _judge_each({good.ref: "know_about", bad.ref: "know_about"}, failing={bad.ref}),
    )

    checked = _check(tmp_path, _Slack([good, bad]))

    assert [item.ref for item in checked.items] == [good.ref]
    assert checked.unjudged == {bad.ref: bad.link}


def test_a_thread_that_cant_be_read_is_kept_for_the_next_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unreadable = thread(message(NOON - dt.timedelta(minutes=5)))
    monkeypatch.setattr(judging, "judge_batch", _judge_each({}))

    checked = _check(tmp_path, _Slack([unreadable], unreadable={unreadable.ref}))

    assert list(checked.unjudged) == [unreadable.ref]


def test_a_thread_the_user_is_in_is_not_judged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    joined = thread(
        message(NOON - dt.timedelta(minutes=9)), message(NOON - dt.timedelta(minutes=5), user_id=ME)
    )
    monkeypatch.setattr(judging, "judge_batch", lambda *_: pytest.fail("judged a thread the user is in"))

    checked = _check(tmp_path, _Slack([joined]))

    assert checked.items == []


def test_a_checkmark_in_open_md_dismisses_its_item(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    question = thread(message(NOON - dt.timedelta(minutes=5)))
    monkeypatch.setattr(judging, "judge_batch", _judge_each({question.ref: "speak_into"}))
    _check(tmp_path, _Slack([question]))
    note = tmp_path / "open.md"
    note.write_text(note.read_text().replace("- [ ]", "- [x]"))

    checked = _check(tmp_path, _Slack([question]), now=NOON + dt.timedelta(minutes=15), fresh=False)

    assert [(item.state, item.reason) for item in checked.items] == [("dismissed", "checked off")]


def test_a_message_search_returns_late_is_still_judged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    late = thread(message(_LAST_CHECK - dt.timedelta(minutes=10)))
    monkeypatch.setattr(judging, "judge_batch", _judge_each({late.ref: "speak_into"}))

    checked = _check(tmp_path, _Slack([late]))

    assert [item.ref for item in checked.items] == [late.ref]


def test_a_retry_in_a_channel_muted_since_is_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = thread(message(NOON - dt.timedelta(days=2)))
    state_path = tmp_path / "state.sqlite"
    state.save(state_path, [], {left.ref: left.link}, _LAST_CHECK)
    monkeypatch.setattr(judging, "judge_batch", lambda *_: pytest.fail("judged a muted channel"))

    checked = _check(tmp_path, _Slack([left]), mute=["dat*"], fresh=False)

    assert (checked.items, checked.unjudged) == ([], {})


def test_a_checkmark_saved_after_the_check_started_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    question = thread(message(NOON - dt.timedelta(minutes=5)))
    monkeypatch.setattr(judging, "judge_batch", _judge_each({question.ref: "speak_into"}))
    _check(tmp_path, _Slack([question]))
    state_path, note = tmp_path / "state.sqlite", tmp_path / "open.md"
    later = NOON + dt.timedelta(minutes=15)

    checked = live.check(
        _as_slack(_Slack([question])),
        state_path,
        store.open_cache(tmp_path / "v.sqlite", "p"),
        _NOTE,
        (),
        later,
    )
    note.write_text(note.read_text().replace("- [ ]", "- [x]"))  # saved while the check was judging
    final = live.publish(checked, state_path, note, later)

    assert [item.state for item in final] == ["dismissed"]
    assert "- [ ]" not in note.read_text() and "- [x]" not in note.read_text()


def test_a_note_left_from_a_failed_publish_still_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    question = thread(message(NOON - dt.timedelta(minutes=5)))
    monkeypatch.setattr(judging, "judge_batch", _judge_each({question.ref: "speak_into"}))
    _check(tmp_path, _Slack([question]))
    note = tmp_path / "open.md"
    note.write_text(note.read_text().replace("- [ ]", "- [x]"))

    def fail(*_args: object) -> None:
        raise OSError("disk full")

    replace = live.os.replace
    monkeypatch.setattr(live.os, "replace", fail)
    with pytest.raises(OSError):
        _check(tmp_path, _Slack([question]), now=NOON + dt.timedelta(minutes=15), fresh=False)
    monkeypatch.setattr(live.os, "replace", replace)

    checked = _check(tmp_path, _Slack([question]), now=NOON + dt.timedelta(minutes=30), fresh=False)

    assert [item.state for item in checked.items] == ["dismissed"]


def test_a_checkmark_saved_while_the_note_is_being_written_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    question = thread(message(NOON - dt.timedelta(minutes=5)))
    monkeypatch.setattr(judging, "judge_batch", _judge_each({question.ref: "speak_into"}))
    _check(tmp_path, _Slack([question]))
    state_path, note, later = (
        tmp_path / "state.sqlite",
        tmp_path / "open.md",
        NOON + dt.timedelta(minutes=15),
    )
    checked = live.check(
        _as_slack(_Slack([question])),
        state_path,
        store.open_cache(tmp_path / "v.sqlite", "p"),
        _NOTE,
        (),
        later,
    )
    render = live.items.render_open_note

    def render_while_the_user_saves(*args: ty.Any) -> str:
        if "- [x]" not in note.read_text():
            note.write_text(note.read_text().replace("- [ ]", "- [x]"))
        return render(*args)

    monkeypatch.setattr(live.items, "render_open_note", render_while_the_user_saves)

    final = live.publish(checked, state_path, note, later)

    assert [item.state for item in final] == ["dismissed"]
    assert [item.state for item in state.load_items(state_path)] == ["dismissed"]
