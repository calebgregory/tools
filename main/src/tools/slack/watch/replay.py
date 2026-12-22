"""What the watcher would have done over a past period, run by run.

    runs      every 15 minutes in working hours; a day's first run also covers the time since the last one
    thread    ----Q--------r----------------->   judged at each run that finds new messages in it
                     ^ speak into   ^ still speak into after the wait: alert about Q

Only what was raised since the day's first run can alert, and only what was raised since the thread's last
alert can alert again. So a question from overnight stays in the morning brief however the thread goes on.

A thread the user is already in, or is mentioned in, belongs to the morning brief, so we skip it from then
on.
"""

import datetime as dt
import typing as ty
from dataclasses import dataclass

from tools.slack.threads import Message, Thread, ThreadRef, as_of, posted_at as _posted_at
from tools.slack.watch.judge import NO_TOPIC, Verdict
from tools.slack.watch.topics import Role

_RUN_EVERY: ty.Final = dt.timedelta(minutes=15)
_WAIT_BY_ROLE: ty.Final[dict[Role, dt.timedelta | None]] = {
    "owner": _RUN_EVERY,
    "active": _RUN_EVERY,
    "contributor": dt.timedelta(hours=1),
    "following": None,  # never alerts
}


@dataclass(frozen=True)
class WorkingTime:
    days: frozenset[int]
    """As `date.weekday()` numbers them, Monday is 0."""
    start: dt.time
    end: dt.time

    def includes(self, moment: dt.datetime) -> bool:
        return moment.weekday() in self.days and self.start <= moment.time() <= self.end


@dataclass(frozen=True)
class AlertPolicy:
    min_score: int
    max_per_day: int


class Run(ty.NamedTuple):
    at: dt.datetime
    since: dt.datetime
    is_first_of_day: bool


class Snapshot(ty.NamedTuple):
    run: Run
    thread: Thread
    """As it stood at the run."""


class Judged(ty.NamedTuple):
    snapshot: Snapshot
    verdict: Verdict


class Alert(ty.NamedTuple):
    at: dt.datetime
    judged: Judged


def yield_runs(since: dt.datetime, until: dt.datetime, working: WorkingTime) -> ty.Iterator[Run]:
    previous = since
    day = since.date()
    while day <= until.date():
        if day.weekday() in working.days:
            at = dt.datetime.combine(day, working.start).astimezone()
            closes = dt.datetime.combine(day, working.end).astimezone()
            is_first_of_day = True
            while at <= min(closes, until):
                if at > since:
                    yield Run(at, previous, is_first_of_day)
                    previous, is_first_of_day = at, False
                at += _RUN_EVERY
        day += dt.timedelta(days=1)


def is_users_own(thread: Thread, user_id: str) -> bool:
    return any(m.user_id == user_id or user_id in m.mentioned_user_ids for m in thread.messages)


def yield_snapshots(
    threads: ty.Iterable[Thread], runs: ty.Sequence[Run], user_id: str
) -> ty.Iterator[Snapshot]:
    """Each thread at each run that finds new messages in it, in the order of the runs."""
    threads = list(threads)
    for run in runs:
        for thread in threads:
            if any(run.since < message.posted_at <= run.at for message in thread.messages):
                standing = as_of(thread, run.at)
                if standing and not is_users_own(standing, user_id):
                    yield Snapshot(run, standing)


def choose_alerts(
    judged: ty.Iterable[Judged],
    runs: ty.Sequence[Run],
    thread_by_ref: ty.Mapping[ThreadRef, Thread],
    role_by_topic: ty.Mapping[str, Role],
    policy: AlertPolicy,
    user_id: str,
) -> list[Alert]:
    judged_by_run: dict[Run, list[Judged]] = {run: [] for run in runs}
    for item in judged:
        judged_by_run[item.snapshot.run].append(item)

    alerts: list[Alert] = []
    alerted_at: dict[ThreadRef, dt.datetime] = {}
    day_opened_at = dt.datetime.max.replace(tzinfo=dt.UTC)
    waiting: dict[ThreadRef, Judged] = {}
    since_by_ref: dict[ThreadRef, dt.datetime] = {}
    for run in runs:
        if run.is_first_of_day:
            waiting, since_by_ref, day_opened_at = {}, {}, run.at
            continue

        for item in judged_by_run[run]:
            ref = item.snapshot.thread.ref
            raised_at = _posted_at(item.verdict.opened_ts) if item.verdict.opened_ts else None
            if (
                item.verdict.kind == "speak_into"
                and item.verdict.score >= policy.min_score
                and raised_at
                and raised_at > max(day_opened_at, alerted_at.get(ref, day_opened_at))
            ):
                if ref not in waiting or waiting[ref].verdict.opened_ts != item.verdict.opened_ts:
                    since_by_ref[ref] = run.at  # a different question waits its own turn
                waiting[ref] = item
            else:
                waiting.pop(ref, None)
                since_by_ref.pop(ref, None)

        def is_ready(ref: ThreadRef, item: Judged) -> bool:
            wait = (
                None if item.verdict.topic == NO_TOPIC else _WAIT_BY_ROLE[role_by_topic[item.verdict.topic]]
            )
            standing = as_of(thread_by_ref[ref], run.at)
            return (
                wait is not None
                and run.at - since_by_ref[ref] >= wait
                and standing is not None
                and not is_users_own(standing, user_id)
            )

        ready = [item for ref, item in waiting.items() if is_ready(ref, item)]
        n_today = sum(alert.at.date() == run.at.date() for alert in alerts)
        by_score = sorted(ready, key=lambda item: item.verdict.score, reverse=True)
        for item in by_score[: max(policy.max_per_day - n_today, 0)]:
            alerts.append(Alert(run.at, item))
            ref = item.snapshot.thread.ref
            alerted_at[ref] = run.at
            del waiting[ref], since_by_ref[ref]
    return alerts


def first_unprompted_reply(thread: Thread, user_id: str) -> Message | None:
    """The user's first message, when somebody else started the thread and nobody had mentioned the user."""
    for i, message in enumerate(thread.messages):
        if user_id in message.mentioned_user_ids:
            return None
        if message.user_id == user_id:
            return message if i > 0 else None
    return None
