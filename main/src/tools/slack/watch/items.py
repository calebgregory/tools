"""What the user still has to look at: one item per thread that needs them or that they should know about.

    verdict on a changed thread ──> updated()          ┌─ open ─┬─> handled   you replied, or it was settled
    your checkmark in open.md  ──> checked_off()  ──>  │        ├─> dismissed you checked it off
    a week passes              ──> expired()           └────────┴─> dismissed a "know about" item expired

A "speak into" item stays open until it is dealt with, so one the user missed between looks is still there.
It opens again only for a new question in its thread.
"""

import datetime as dt
import hashlib
import json
import re
import typing as ty

from tools.slack.threads import Thread, ThreadRef, posted_at
from tools.slack.watch import replay
from tools.slack.watch.judge import Verdict

Kind = ty.Literal["speak_into", "know_about"]
State = ty.Literal["open", "handled", "dismissed"]
Reason = ty.Literal["", "you replied", "you were mentioned", "settled", "checked off", "expired"]

_KNOW_ABOUT_LASTS: ty.Final = dt.timedelta(days=7)
_SETTLED_SHOWS_FOR: ty.Final = dt.timedelta(days=1)
_CHECKED_ID: ty.Final = re.compile(r"^- \[[xX]\] .* <!-- (sw-[0-9a-f]{12}) -->$", re.MULTILINE)


class Item(ty.NamedTuple):
    ref: ThreadRef
    link: str
    channel_name: str
    kind: Kind
    topic: str
    score: int
    why: str
    author: str
    raised_at: dt.datetime
    """When the message that needs the user was posted, or the thread's latest for a "know about" item."""
    opened_ts: str
    found_at: dt.datetime
    updated_at: dt.datetime
    state: State = "open"
    reason: Reason = ""
    alerted_at: dt.datetime | None = None

    @property
    def id(self) -> str:
        """Names this version of the item. A new question in the thread gets a new one, so a checkmark
        on the old question can't dismiss it."""
        version = f"{self.ref.channel_id} {self.ref.root_ts} {self.opened_ts or self.found_at.isoformat()}"
        return f"sw-{hashlib.sha256(version.encode()).hexdigest()[:12]}"


def _raised_by(thread: Thread, verdict: Verdict) -> tuple[str, dt.datetime]:
    message = next((m for m in thread.messages if m.ts == verdict.opened_ts), thread.messages[-1])
    return message.author, message.posted_at


def _closed(item: Item, reason: Reason, now: dt.datetime) -> Item:
    state: State = "handled" if reason in ("you replied", "you were mentioned", "settled") else "dismissed"
    return item._replace(state=state, reason=reason, updated_at=now)


def updated(
    existing: Item | None, thread: Thread, verdict: Verdict, now: dt.datetime, user_id: str
) -> Item | None:
    """The item after the latest verdict on `thread`, as it stands now; None if there is none."""
    if replay.is_users_own(thread, user_id):
        replied = any(message.user_id == user_id for message in thread.messages)
        reason: Reason = "you replied" if replied else "you were mentioned"
        return _closed(existing, reason, now) if existing and existing.state == "open" else existing

    if verdict.kind == "skip" or (
        verdict.kind == "know_about" and existing and existing.kind == "speak_into"
    ):
        needed_them = existing is not None and existing.state == "open" and existing.kind == "speak_into"
        return _closed(existing, "settled", now) if needed_them and existing else existing

    is_new_question = (
        existing is not None
        and existing.state != "open"
        and verdict.kind == "speak_into"
        and posted_at(verdict.opened_ts)
        > (posted_at(existing.opened_ts) if existing.opened_ts else existing.raised_at)
    )
    if existing is not None and existing.state != "open" and not is_new_question:
        return existing

    author, raised_at = _raised_by(thread, verdict)
    return Item(
        ref=thread.ref,
        link=thread.link,
        channel_name=thread.channel_name,
        kind=verdict.kind,
        topic=verdict.topic,
        score=verdict.score,
        why=verdict.why,
        author=author,
        raised_at=raised_at,
        opened_ts=verdict.opened_ts,
        found_at=existing.found_at if existing and not is_new_question else now,
        updated_at=now,
        alerted_at=existing.alerted_at if existing and not is_new_question else None,
    )


def checked_ids(open_note: str) -> set[str]:
    """The items checked off in `open.md`, by the id at the end of each line."""
    return set(_CHECKED_ID.findall(open_note))


def checked_off(items: ty.Iterable[Item], ids: ty.Collection[str], now: dt.datetime) -> list[Item]:
    return [
        _closed(item, "checked off", now) if item.state == "open" and item.id in ids else item
        for item in items
    ]


def expired(items: ty.Iterable[Item], now: dt.datetime) -> list[Item]:
    return [
        _closed(item, "expired", now)
        if item.state == "open" and item.kind == "know_about" and now - item.found_at > _KNOW_ABOUT_LASTS
        else item
        for item in items
    ]


def _one_line(text: str) -> str:
    """Slack's and Claude's text, made unable to start a line of its own or to fake an id."""
    return " ".join(text.split()).replace("<!--", "<!-").replace("-->", "->")


def _line(item: Item, *, box: bool = True) -> str:
    text = _one_line(
        f"{item.raised_at:%a %H:%M} [#{item.channel_name}]({item.link}) · {item.topic} · {item.why}"
    )
    return f"- [ ] {text} <!-- {item.id} -->" if box else f"- {text}"


def render_open_note(items: ty.Sequence[Item], unjudged: ty.Sequence[str], now: dt.datetime) -> str:
    """`open.md`. The user checks items off in it; `checked_ids` reads the checkmarks back."""

    def newest_first(kind: Kind) -> list[Item]:
        chosen = [item for item in items if item.state == "open" and item.kind == kind]
        return sorted(chosen, key=lambda item: item.raised_at, reverse=True)

    settled = [
        item for item in items if item.reason == "settled" and now - item.updated_at <= _SETTLED_SHOWS_FOR
    ]
    sections = [
        ("Speak into", [_line(item) for item in newest_first("speak_into")]),
        ("Know about", [_line(item) for item in newest_first("know_about")]),
        ("Settled by someone else since yesterday", [_line(item, box=False) for item in settled]),
        ("Couldn't judge; trying again next run", [f"- {_one_line(link)}" for link in unjudged]),
    ]
    return "\n".join(
        [
            f"# Slack: still open (updated {now:%a %H:%M})",
            "",
            "Check an item off when you're done with it.",
            *(line for title, lines in sections if lines for line in ("", f"## {title}", "", *lines)),
            "",
        ]
    )


def as_json(items: ty.Iterable[Item], since: dt.datetime, last_checked_at: dt.datetime | None) -> str:
    """For the morning brief: every open item, and any other that changed since `since`."""
    chosen = [item for item in items if item.state == "open" or item.updated_at >= since]
    return json.dumps(
        {
            "last_checked_at": last_checked_at.isoformat() if last_checked_at else None,
            "items": [
                {
                    "permalink": item.link,
                    "channel": item.channel_name,
                    "author": item.author,
                    "posted_at": item.raised_at.isoformat(),
                    "kind": item.kind.replace("_", "-"),
                    "topic": item.topic,
                    "score": item.score,
                    "why": item.why,
                    "alerted_at": item.alerted_at.isoformat() if item.alerted_at else None,
                    "state": item.state,
                }
                for item in sorted(chosen, key=lambda item: item.raised_at)
            ],
        },
        indent=2,
    )
