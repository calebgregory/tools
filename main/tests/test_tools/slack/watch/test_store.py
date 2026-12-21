import contextlib
import datetime as dt
import sqlite3
from pathlib import Path

from tools.slack.threads import Message, Thread, ThreadRef
from tools.slack.watch.judge import Verdict
from tools.slack.watch import store
from tools.slack.watch.store import VerdictStore

_VERDICT = Verdict("know_about", "Boats", 60, "why", "", lowered_why="first reason")


def _thread(*, root_text: str = "secret", reply_text: str = "reply") -> Thread:
    root_ts, reply_ts = "1000000001.000000", "1000000002.000000"
    messages = (Message(root_ts, "U1", "Ana", root_text), Message(reply_ts, "U2", "Ben", reply_text))
    return Thread(ThreadRef("C1", root_ts), "data", "", messages)


def test_a_verdict_holds_for_the_same_messages_and_prompt(tmp_path: Path) -> None:
    path = tmp_path / "v.sqlite"

    VerdictStore(path, "a").put(_thread(), _VERDICT)

    assert VerdictStore(path, "a").get(_thread()) == _VERDICT
    assert VerdictStore(path, "b").get(_thread()) is None


def test_an_edit_to_an_earlier_message_is_judged_afresh(tmp_path: Path) -> None:
    store = VerdictStore(tmp_path / "v.sqlite", "a")

    store.put(_thread(), _VERDICT)

    assert store.get(_thread(root_text="edited")) is None


def test_verdicts_are_deleted_after_90_days(tmp_path: Path) -> None:
    path = tmp_path / "v.sqlite"
    judged_at = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    VerdictStore(path, "a", now=judged_at).put(_thread(), _VERDICT)

    on_day_90 = VerdictStore(path, "a", now=judged_at + dt.timedelta(days=90)).get(_thread())
    after_day_90 = VerdictStore(path, "a", now=judged_at + dt.timedelta(days=90, seconds=1)).get(_thread())

    assert on_day_90 == _VERDICT
    assert after_day_90 is None


def test_a_table_from_an_older_version_is_replaced(tmp_path: Path) -> None:
    path = tmp_path / "v.sqlite"
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE verdicts (channel_id TEXT, last_ts TEXT, prompt_key TEXT, judged_at TEXT)")

    store = VerdictStore(path, "a")
    found_before = store.get(_thread())
    store.put(_thread(), _VERDICT)

    assert found_before is None
    assert VerdictStore(path, "a").get(_thread()) == _VERDICT


def test_each_schema_has_its_own_default_file() -> None:
    assert store.DEFAULT_PATH.name == f"verdicts-v{store._SCHEMA_VERSION}.sqlite"
