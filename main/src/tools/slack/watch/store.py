"""Verdicts already paid for, in SQLite on this machine.

A row holds which thread it was, the verdict and a one-line reason, which may quote a message.
"""

import contextlib
import datetime as dt
import hashlib
import logging
import sqlite3
import typing as ty
from dataclasses import dataclass
from pathlib import Path

from tools.slack.threads import Thread
from tools.slack.watch.judge import Verdict, render_messages

logger = logging.getLogger(__name__)


_SCHEMA_VERSION: ty.Final = 3
DEFAULT_PATH: ty.Final = Path.home() / f".local/state/slackwatch/verdicts-v{_SCHEMA_VERSION}.sqlite"
"""Named for its schema, so a new schema starts its own file and leaves the old one, and any process still
using it, alone."""
_CREATE: ty.Final = """
CREATE TABLE IF NOT EXISTS verdicts (
    channel_id TEXT, root_ts TEXT, messages_digest TEXT, prompt_digest TEXT,
    kind TEXT, topic TEXT, score INTEGER, why TEXT, opened_ts TEXT, lowered_why TEXT,
    judged_at TEXT,
    PRIMARY KEY (channel_id, root_ts, messages_digest, prompt_digest)
)
"""


_KEEP_FOR: ty.Final = dt.timedelta(days=90)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True)
class VerdictCache:
    """A verdict holds for the exact messages and the exact prompt, note and models it came from."""

    path: Path
    prompt_digest: str
    judged_at: dt.datetime
    """Stamped on each verdict put now; verdicts older than 90 days before it are gone."""


def open_cache(path: Path, prompt_version: str, *, now: dt.datetime | None = None) -> VerdictCache:
    """Makes the table if it's missing, replacing one of an older schema, and deletes expired verdicts."""
    cache = VerdictCache(path, _digest(prompt_version), (now or dt.datetime.now(dt.UTC)).astimezone(dt.UTC))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _connect(cache) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != _SCHEMA_VERSION:
            # Verdicts can be asked for again, so an older table is replaced rather than migrated.
            logger.warning("starting an empty verdict table in %s", path)
            db.execute("DROP TABLE IF EXISTS verdicts")
            db.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        db.execute(_CREATE)
        expired = (cache.judged_at - _KEEP_FOR).isoformat(timespec="seconds")
        n_deleted = db.execute("DELETE FROM verdicts WHERE judged_at < ?", (expired,)).rowcount
    if n_deleted:
        logger.info("deleted %d verdicts older than %d days", n_deleted, _KEEP_FOR.days)
    return cache


@contextlib.contextmanager
def _connect(cache: VerdictCache) -> ty.Iterator[sqlite3.Connection]:
    """A connection per use, since judging runs in several threads."""
    with contextlib.closing(sqlite3.connect(cache.path, timeout=30)) as db, db:
        yield db


def get(cache: VerdictCache, thread: Thread) -> Verdict | None:
    with _connect(cache) as db:
        row = db.execute(
            "SELECT kind, topic, score, why, opened_ts, lowered_why FROM verdicts"
            " WHERE channel_id = ? AND root_ts = ? AND messages_digest = ? AND prompt_digest = ?",
            (*thread.ref, _digest(render_messages(thread)), cache.prompt_digest),
        ).fetchone()
    return Verdict(*row) if row else None


def put(cache: VerdictCache, thread: Thread, verdict: Verdict) -> None:
    with _connect(cache) as db:
        db.execute(
            "INSERT OR REPLACE INTO verdicts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                *thread.ref,
                _digest(render_messages(thread)),
                cache.prompt_digest,
                *verdict,
                cache.judged_at.isoformat(timespec="seconds"),
            ),
        )
