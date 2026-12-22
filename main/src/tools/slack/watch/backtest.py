"""Fetch a past period from Slack, judge it as the watcher would have, and collect what the report needs."""

import datetime as dt
import itertools
import logging
import typing as ty
from dataclasses import dataclass
from pathlib import Path

from thds.core import parallel
from thds.core.thunks import thunking

from tools.slack import threads as slack_threads
from tools.slack.threads import Slack, Thread, ThreadRef
from tools.slack.watch import judge, judging, replay, store
from tools.slack.watch.replay import Alert, AlertPolicy, Judged, Run, Snapshot, WorkingTime
from tools.slack.watch.topics import TopicsNote

logger = logging.getLogger(__name__)


class Discovery(ty.NamedTuple):
    refs: frozenset[ThreadRef]
    n_channels: int
    found_by_search: frozenset[tuple[str, str]]
    """Channel ID and ts of every message search returned, muted channels included."""


class SearchCheck(ty.NamedTuple):
    """Search against the messages read directly from the same channels."""

    n_read_directly: int
    n_missed: int


class Joined(ty.NamedTuple):
    """A thread the user joined without being asked, judged as it stood just before."""

    thread: Thread
    replied_at: dt.datetime
    verdict: judge.Verdict


@dataclass(frozen=True)
class Backtest:
    since: dt.datetime
    until: dt.datetime
    user_id: str
    n_channels: int
    n_working_days: int
    search_check: SearchCheck
    thread_by_ref: dict[ThreadRef, Thread]
    judged: list[Judged]
    alerts: list[Alert]
    joined: list[Joined]
    cost_usd: float
    """Of the calls this run made; verdicts already stored cost nothing."""


def _discover(slack: Slack, since: dt.datetime, until: dt.datetime, mute: ty.Sequence[str]) -> Discovery:
    days = [since.date() + dt.timedelta(days=n) for n in range((until.date() - since.date()).days + 1)]
    found_anywhere: set[ThreadRef] = set()
    messages: set[tuple[str, str]] = set()
    for day in days:
        on_day = slack_threads.search(slack, day)
        logger.info("%s: search found %d threads", day, len(on_day.refs))
        found_anywhere |= on_day.refs
        messages |= on_day.messages

    channels = [
        slack_threads.channel(slack, channel_id)
        for channel_id in sorted({r.channel_id for r in found_anywhere})
    ]
    watched_ids = {c.id for c in channels if c.is_readable and not judging.is_muted(c.name, mute)}
    found_by_search = {ref for ref in found_anywhere if ref.channel_id in watched_ids}
    roots = {
        ref for channel_id in watched_ids for ref in slack_threads.channel_roots(slack, channel_id, since)
    }
    return Discovery(
        refs=frozenset(found_by_search | roots),
        n_channels=len(watched_ids),
        found_by_search=frozenset(messages),
    )


def _check_search(
    discovery: Discovery, threads: ty.Iterable[Thread], since: dt.datetime, until: dt.datetime
) -> SearchCheck:
    read_directly = {
        (thread.ref.channel_id, message.ts)
        for thread in threads
        for message in thread.messages
        if since < message.posted_at <= until
    }
    return SearchCheck(len(read_directly), len(read_directly - discovery.found_by_search))


class _Work(ty.NamedTuple):
    threads: tuple[Thread, ...]
    now: dt.datetime
    run: Run | None
    """None for a thread judged as it stood before the user joined it."""


def _yield_work(snapshots: ty.Iterable[Snapshot]) -> ty.Iterator[_Work]:
    for run, of_run in itertools.groupby(snapshots, key=lambda snapshot: snapshot.run):
        for batch in itertools.batched((snapshot.thread for snapshot in of_run), judging.THREADS_PER_CALL):
            yield _Work(batch, run.at, run)


def _before_joining(thread: Thread, user_id: str) -> _Work | None:
    reply = replay.first_unprompted_reply(thread, user_id)
    if reply is None:
        return None
    standing = slack_threads.as_of(thread, reply.posted_at - dt.timedelta(microseconds=1))
    return _Work((standing,), reply.posted_at, None) if standing else None


def run_backtest(
    slack: Slack,
    since: dt.datetime,
    until: dt.datetime,
    note: TopicsNote,
    mute: ty.Sequence[str],
    working: WorkingTime,
    policy: AlertPolicy,
    store_path: Path,
) -> Backtest:
    discovery = _discover(slack, since, until, mute)
    logger.info("reading %d threads in %d channels", len(discovery.refs), discovery.n_channels)
    fetched = parallel.yield_results(
        [thunking(slack_threads.thread)(slack, ref) for ref in sorted(discovery.refs)],
        executor_cm=judging.slack_pool(),
        named="slack threads",
    )
    read = judging.still_readable(slack, (thread for thread in fetched if thread is not None))
    thread_by_ref = {thread.ref: thread for thread in read}

    user_id = slack.session.user_id
    user_name = slack_threads.user_name(slack, user_id)
    runs = list(replay.yield_runs(since, until, working))
    in_period = [t for t in thread_by_ref.values() if t.messages[-1].posted_at > since]
    joining = [
        work
        for thread in in_period
        if (work := _before_joining(thread, user_id)) and since < work.now <= until
    ]
    works = [*_yield_work(replay.yield_snapshots(in_period, runs, user_id)), *joining]
    logger.info("judging %d batches", len(works))

    cache = store.open_cache(store_path, judge.prompt_version(note, user_name))

    def judge_work(work: _Work) -> tuple[_Work, judging.JudgedBatch]:
        return work, judging.judge_batch(work.threads, work.now, note, user_name, cache)

    results = list(
        parallel.yield_results(
            [thunking(judge_work)(work) for work in works],
            executor_cm=judging.claude_pool(),
            named="claude calls",
        )
    )
    judged = [
        Judged(Snapshot(work.run, thread), verdict)
        for work, batch in results
        if work.run
        for thread, verdict in zip(work.threads, batch.verdicts, strict=True)
    ]
    return Backtest(
        since=since,
        until=until,
        user_id=user_id,
        n_channels=discovery.n_channels,
        n_working_days=len({run.at.date() for run in runs}),
        search_check=_check_search(discovery, read, since, until),
        thread_by_ref=thread_by_ref,
        judged=sorted(judged, key=lambda item: item.snapshot.run.at),
        alerts=replay.choose_alerts(judged, runs, thread_by_ref, note.role_by_topic, policy, user_id),
        joined=sorted(
            (
                Joined(thread_by_ref[work.threads[0].ref], work.now, batch.verdicts[0])
                for work, batch in results
                if work.run is None
            ),
            key=lambda joined: joined.replied_at,
        ),
        cost_usd=sum(batch.cost_usd for _, batch in results),
    )
