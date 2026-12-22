"""One live check: judge the threads with new messages since the last check, and update the items.

    search since the last check ─> new messages ─> their threads ─> judge ─> items ─> open.md
                                                     + threads left from a failed run

A thread that can't be read or judged doesn't stop the run: it is listed in open.md and tried again next
time.
"""

import datetime as dt
import itertools
import logging
import os
import typing as ty
from pathlib import Path

from tools.slack import api
from tools.slack import threads as slack_threads
from tools.slack.threads import Slack, Thread, ThreadRef, posted_at
from tools.slack.watch import items, judging, replay, state, store
from tools.slack.watch.items import Item
from tools.slack.watch.judge import Verdict
from tools.slack.watch.topics import TopicsNote

logger = logging.getLogger(__name__)

_FIRST_LOOK_BACK: ty.Final = dt.timedelta(days=1)
_PUBLISH_ATTEMPTS: ty.Final = 5
_SEARCH_OVERLAP: ty.Final = dt.timedelta(hours=2)
"""Each check searches this far before the last one, for messages search hadn't indexed yet. A thread that
hasn't changed since it was judged costs nothing: its verdict is in the cache."""
_NO_VERDICT: ty.Final = Verdict("skip", "none", 0, "", "")


class Checked(ty.NamedTuple):
    items: list[Item]
    unjudged: dict[ThreadRef, str]
    n_threads: int
    cost_usd: float


def _is_watched(slack: Slack, channel_id: str, mute: ty.Sequence[str]) -> bool:
    channel = slack_threads.channel(slack, channel_id)
    return channel.is_readable and not judging.is_muted(channel.name, mute)


def _threads_posted_in(slack: Slack, since: dt.datetime, now: dt.datetime) -> set[ThreadRef]:
    """Threads with a message posted after `since`, in any channel search can see."""
    days = [since.date() + dt.timedelta(days=n) for n in range((now.date() - since.date()).days + 1)]
    return {
        ref
        for day in days
        for (_, ts), ref in slack_threads.search(slack, day).thread_by_message.items()
        if posted_at(ts) > since
    }


def _read(slack: Slack, refs: ty.Iterable[ThreadRef]) -> tuple[list[Thread], set[ThreadRef]]:
    """The threads, and those that couldn't be read now."""
    threads, failed = [], set()
    for ref in refs:
        try:
            thread = slack_threads.thread(slack, ref)
        except (api.SlackError, ValueError) as error:
            logger.warning("couldn't read %s %s: %s", *ref, error)
            failed.add(ref)
            continue
        if thread is not None:
            threads.append(thread)
    return judging.still_readable(slack, threads), failed


def check(
    slack: Slack,
    state_path: Path,
    verdicts: store.VerdictCache,
    note: TopicsNote,
    mute: ty.Sequence[str],
    now: dt.datetime,
) -> Checked:
    since = state.last_checked_at(state_path) or now - _FIRST_LOOK_BACK
    left_over = state.unjudged(state_path)
    candidates = _threads_posted_in(slack, since - _SEARCH_OVERLAP, now) | set(left_over)
    watched = {ref for ref in candidates if _is_watched(slack, ref.channel_id, mute)}  # retries too
    threads, unreadable = _read(slack, sorted(watched))
    user_id = slack.session.user_id
    user_name = slack_threads.user_name(slack, user_id)
    logger.info("judging %d threads with new messages since %s", len(threads), f"{since:%a %H:%M}")

    users_own = [thread for thread in threads if replay.is_users_own(thread, user_id)]
    verdict_by_ref = {thread.ref: _NO_VERDICT for thread in users_own}
    unjudged = {
        ref: left_over.get(ref) or f"channel {ref.channel_id}, thread {ref.root_ts}" for ref in unreadable
    }
    cost_usd = 0.0
    to_judge = [thread for thread in threads if not replay.is_users_own(thread, user_id)]
    for batch in itertools.batched(to_judge, judging.THREADS_PER_CALL):
        try:
            judged = judging.judge_batch(batch, now, note, user_name, verdicts)
        except RuntimeError as error:  # Claude gave no usable answer; claude.ask says why
            logger.warning("couldn't judge %d threads: %s", len(batch), error)
            unjudged |= {thread.ref: thread.link for thread in batch}
            continue
        cost_usd += judged.cost_usd
        verdict_by_ref |= {
            thread.ref: verdict for thread, verdict in zip(batch, judged.verdicts, strict=True)
        }

    item_by_ref = {item.ref: item for item in state.load_items(state_path)}
    for thread in threads:
        if thread.ref in verdict_by_ref:
            updated = items.updated(
                item_by_ref.get(thread.ref), thread, verdict_by_ref[thread.ref], now, user_id
            )
            if updated is not None:
                item_by_ref[thread.ref] = updated

    return Checked(list(item_by_ref.values()), unjudged, len(threads), cost_usd)


def publish(checked: Checked, state_path: Path, open_note: Path, now: dt.datetime) -> list[Item]:
    """Apply the user's latest checkmarks, save, and replace open.md in one step.

    The note is read again just before the replace, and the whole step repeats if it changed meanwhile.
    A checkmark binds to one version of an item, so a note left over from a failed run can't dismiss a newer
    question.

    Limitation: a save that lands in the instant between that last read and the replace loses its
    checkmark, and the item shows again unchecked. An editor takes no file lock, so a file that both write
    can't be made safe. We accepted this as a known limitation on 2026-12-21.
    """
    open_note.parent.mkdir(parents=True, exist_ok=True)
    draft = open_note.with_name(f".{open_note.name}.writing")
    final = checked.items
    for _ in range(_PUBLISH_ATTEMPTS):
        marked = open_note.read_text() if open_note.exists() else ""
        final = items.expired(items.checked_off(checked.items, items.checked_ids(marked), now), now)
        state.save(state_path, final, checked.unjudged, now)
        draft.write_text(items.render_open_note(final, list(checked.unjudged.values()), now))
        still_marked = open_note.read_text() if open_note.exists() else ""
        if still_marked == marked:
            os.replace(draft, open_note)
            return final
    logger.warning("open.md kept changing; left it as it is, and saved its checkmarks")
    draft.unlink(missing_ok=True)
    return final
