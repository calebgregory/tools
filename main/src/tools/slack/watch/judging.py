"""Judging threads, as both the backtest and the live check do it."""

import concurrent.futures
import datetime as dt
import fnmatch
import typing as ty

from tools.slack import threads as slack_threads
from tools.slack.threads import Slack, Thread
from tools.slack.watch import judge, store
from tools.slack.watch.topics import TopicsNote

_SLACK_WORKERS: ty.Final = 4  # Slack allows about 50 thread reads a minute, so more only wait
_CLAUDE_WORKERS: ty.Final = 6
THREADS_PER_CALL: ty.Final = 8


def claude_pool() -> concurrent.futures.Executor:
    return concurrent.futures.ThreadPoolExecutor(_CLAUDE_WORKERS)


def slack_pool() -> concurrent.futures.Executor:
    return concurrent.futures.ThreadPoolExecutor(_SLACK_WORKERS)


def is_muted(channel_name: str, mute: ty.Sequence[str]) -> bool:
    return any(fnmatch.fnmatchcase(channel_name, pattern) for pattern in mute)


def still_readable(slack: Slack, threads: ty.Iterable[Thread]) -> list[Thread]:
    """Drops any channel that turned private, or that the user left, while we were reading."""
    threads = list(threads)
    readable = {
        channel_id: slack_threads.channel_now(slack, channel_id).is_readable
        for channel_id in {thread.ref.channel_id for thread in threads}
    }
    return [thread for thread in threads if readable[thread.ref.channel_id]]


class JudgedBatch(ty.NamedTuple):
    verdicts: list[judge.Verdict]
    cost_usd: float


def judge_batch(
    batch: ty.Sequence[Thread],
    now: dt.datetime,
    note: TopicsNote,
    user_name: str,
    cache: store.VerdictCache,
) -> JudgedBatch:
    """The first reader's verdicts, with each `speak_into` read again by the second reader."""
    stored = [store.get(cache, thread) for thread in batch]
    unjudged = [i for i, verdict in enumerate(stored) if verdict is None]
    verdict_by_index = {i: verdict for i, verdict in enumerate(stored) if verdict is not None}
    cost_usd = 0.0
    if unjudged:
        first = judge.judge([batch[i] for i in unjudged], now, note, user_name, "first")
        fresh = dict(zip(unjudged, first.value, strict=True))
        cost_usd += first.cost_usd

        to_confirm = [i for i, verdict in fresh.items() if verdict.kind == "speak_into"]
        if to_confirm:
            second = judge.judge([batch[i] for i in to_confirm], now, note, user_name, "second")
            fresh |= {
                i: confirmed
                if confirmed.kind == "speak_into"
                else confirmed._replace(lowered_why=fresh[i].why)
                for i, confirmed in zip(to_confirm, second.value, strict=True)
            }
            cost_usd += second.cost_usd

        for i, verdict in fresh.items():
            store.put(cache, batch[i], verdict)
        verdict_by_index |= fresh
    return JudgedBatch([verdict_by_index[i] for i in range(len(batch))], cost_usd)
