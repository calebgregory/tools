import concurrent.futures
import contextlib
import datetime as dt
import sqlite3
from pathlib import Path

from tools.slack.threads import ThreadRef
from tools.slack.watch import state

from .items.shared import NOON, item


def test_a_saved_run_reads_back(tmp_path: Path) -> None:
    path = tmp_path / "state.sqlite"
    saved = [item(), item(link="https://x.slack.com/2", ref=ThreadRef("C1", "2"), alerted_at=NOON)]
    unjudged = {ThreadRef("C2", "3"): "https://x.slack.com/3"}

    state.save(path, saved, unjudged, NOON)

    assert (state.load_items(path), state.unjudged(path), state.last_checked_at(path)) == (
        saved,
        unjudged,
        NOON,
    )


def test_a_run_replaces_the_threads_left_to_judge(tmp_path: Path) -> None:
    path = tmp_path / "state.sqlite"
    state.save(path, [], {ThreadRef("C2", "3"): "link"}, NOON)

    state.save(path, [], {}, NOON + dt.timedelta(minutes=15))

    assert state.unjudged(path) == {}


def test_opening_an_existing_file_keeps_its_items(tmp_path: Path) -> None:
    path = tmp_path / "state.sqlite"
    state.save(path, [item()], {}, NOON)

    state.last_checked_at(path)

    with contextlib.closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == len(state._MIGRATIONS)
    assert state.load_items(path) == [item()]


def test_a_second_check_waits_for_the_first(tmp_path: Path) -> None:
    with state.only_run(tmp_path) as first, state.only_run(tmp_path) as second:
        assert (first, second) == (True, False)

    with state.only_run(tmp_path) as later:
        assert later


def test_two_processes_can_open_a_new_file_at_once(tmp_path: Path) -> None:
    path = tmp_path / "state.sqlite"

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        read = list(pool.map(lambda _: state.load_items(path), range(8)))

    assert read == [[]] * 8
    with contextlib.closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == len(state._MIGRATIONS)
