"""What the live check remembers between runs: the items, when it last checked, and threads to judge again.

Unlike the verdict cache, this can't be asked for again (it holds the user's checkmarks), so a schema
change is a migration appended to `_MIGRATIONS`, never a fresh file.
"""

import contextlib
import datetime as dt
import fcntl
import sqlite3
import typing as ty
from pathlib import Path

from tools.slack.threads import ThreadRef
from tools.slack.watch.items import Item

DEFAULT_DIR: ty.Final = Path.home() / ".local/state/slackwatch"
DEFAULT_PATH: ty.Final = DEFAULT_DIR / "state.sqlite"

_MIGRATIONS: ty.Final = (
    """
    CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE items (
        channel_id TEXT, root_ts TEXT, link TEXT, channel_name TEXT, kind TEXT, topic TEXT, score INTEGER,
        why TEXT, author TEXT, raised_at TEXT, opened_ts TEXT, found_at TEXT, updated_at TEXT, state TEXT,
        reason TEXT, alerted_at TEXT,
        PRIMARY KEY (channel_id, root_ts)
    );
    CREATE TABLE unjudged (channel_id TEXT, root_ts TEXT, link TEXT, PRIMARY KEY (channel_id, root_ts));
    """,
)
_ITEM_COLUMNS: ty.Final = (
    "channel_id, root_ts, link, channel_name, kind, topic, score, why, author, raised_at, opened_ts, found_at,"
    " updated_at, state, reason, alerted_at"
)


def _time(value: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(value) if value else None


def _item(row: tuple[ty.Any, ...]) -> Item:
    channel_id, root_ts, link, channel_name, kind, topic, score, why, author, *times_and_state = row
    raised_at, opened_ts, found_at, updated_at, state, reason, alerted_at = times_and_state
    return Item(
        ref=ThreadRef(channel_id, root_ts),
        link=link,
        channel_name=channel_name,
        kind=kind,
        topic=topic,
        score=score,
        why=why,
        author=author,
        raised_at=dt.datetime.fromisoformat(raised_at),
        opened_ts=opened_ts,
        found_at=dt.datetime.fromisoformat(found_at),
        updated_at=dt.datetime.fromisoformat(updated_at),
        state=state,
        reason=reason,
        alerted_at=_time(alerted_at),
    )


def _migrate(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.closing(sqlite3.connect(path, timeout=30, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")  # so two processes opening a new file don't both migrate it
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            for n, migration in enumerate(_MIGRATIONS[version:], start=version + 1):
                for statement in filter(str.strip, migration.split(";")):
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {n}")
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise


@contextlib.contextmanager
def _connect(path: Path) -> ty.Iterator[sqlite3.Connection]:
    """A connection to the state file, brought up to the current schema first."""
    _migrate(path)
    with contextlib.closing(sqlite3.connect(path, timeout=30)) as db, db:
        yield db


def last_checked_at(path: Path) -> dt.datetime | None:
    with _connect(path) as db:
        row = db.execute("SELECT value FROM meta WHERE key = 'last_checked_at'").fetchone()
    return _time(row[0]) if row else None


def load_items(path: Path) -> list[Item]:
    with _connect(path) as db:
        return [_item(row) for row in db.execute(f"SELECT {_ITEM_COLUMNS} FROM items")]


def unjudged(path: Path) -> dict[ThreadRef, str]:
    """Each thread a run couldn't judge, with its link."""
    with _connect(path) as db:
        rows = db.execute("SELECT channel_id, root_ts, link FROM unjudged").fetchall()
    return {ThreadRef(channel_id, root_ts): link for channel_id, root_ts, link in rows}


def save(
    path: Path, items: ty.Iterable[Item], unjudged: ty.Mapping[ThreadRef, str], checked_at: dt.datetime
) -> None:
    """One run's results, all at once."""
    rows = [
        (
            *item.ref,
            item.link,
            item.channel_name,
            item.kind,
            item.topic,
            item.score,
            item.why,
            item.author,
            item.raised_at.isoformat(),
            item.opened_ts,
            item.found_at.isoformat(),
            item.updated_at.isoformat(),
            item.state,
            item.reason,
            item.alerted_at.isoformat() if item.alerted_at else None,
        )
        for item in items
    ]
    with _connect(path) as db:
        db.executemany(
            f"INSERT OR REPLACE INTO items ({_ITEM_COLUMNS}) VALUES ({', '.join('?' * 16)})", rows
        )
        db.execute("DELETE FROM unjudged")
        db.executemany(
            "INSERT INTO unjudged VALUES (?, ?, ?)", [(*ref, link) for ref, link in unjudged.items()]
        )
        db.execute("INSERT OR REPLACE INTO meta VALUES ('last_checked_at', ?)", (checked_at.isoformat(),))


@contextlib.contextmanager
def only_run(state_dir: Path) -> ty.Iterator[bool]:
    """Whether this process may check now. False while another check runs, as when one outlasts its 15 minutes."""
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (state_dir / "check.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
