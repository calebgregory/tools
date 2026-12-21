"""Items the user has muted. A muted item comes back once something new happens on it, that is, once its
version moves on: a new reply, a new push, another due date."""

import collections
import dataclasses
import datetime as dt
import json
import typing as ty
from pathlib import Path

from tools.morning_brief.model import Brief, Item, Section

ORDERED: ty.Final = "at:"
"""Starts a version that grows with each new thing, such as the time of the newest reply. Such a version
moves on only when it grows, since a run that saw less of a thread finds an older newest reply."""
_FORGET_AFTER: ty.Final = dt.timedelta(days=90)
"""A mute for an item that hasn't been seen for this long is dropped, so the file doesn't grow for ever."""


@dataclasses.dataclass(frozen=True)
class Mute:
    key: str
    version: str
    title: str
    """For listing the mutes; the key alone says little."""
    _: dataclasses.KW_ONLY
    muted_at: dt.datetime
    seen_at: dt.datetime
    """When a brief last had the item."""
    number: int
    """What `muted` lists it as and `unmute` takes. No other mute ever gets it, so a retried or stale
    `unmute` can't name another."""


def path(pages_dir: Path) -> Path:
    return pages_dir / "muted.json"


class Mutes(ty.NamedTuple):
    by_key: dict[str, Mute]
    last_number: int
    """The highest number ever given, kept when its mute ends, so that no number is given twice."""


NONE: ty.Final = Mutes({}, 0)


def _mute(data: dict[str, ty.Any]) -> Mute:
    return Mute(
        data["key"],
        data["version"],
        data["title"],
        muted_at=dt.datetime.fromisoformat(data["muted_at"]),
        seen_at=dt.datetime.fromisoformat(data["seen_at"]),
        number=data["number"],
    )


def load(mutes_path: Path) -> Mutes:
    if not mutes_path.exists():
        return NONE
    data = json.loads(mutes_path.read_text())
    mutes = [_mute(each) for each in data["mutes"]]
    return Mutes({mute.key: mute for mute in mutes}, data["last_number"])


def to_json(mutes: Mutes) -> str:
    entries = sorted(mutes.by_key.values(), key=lambda mute: mute.number)
    return json.dumps(
        {
            "last_number": mutes.last_number,
            "mutes": [
                {
                    **dataclasses.asdict(mute),
                    "muted_at": mute.muted_at.isoformat(),
                    "seen_at": mute.seen_at.isoformat(),
                }
                for mute in entries
            ],
        },
        indent=2,
    )


def _has_moved_on(version: str, muted_version: str) -> bool:
    if version.startswith(ORDERED) and muted_version.startswith(ORDERED):
        return version > muted_version  # the times in them sort as text
    return bool(version) and version != muted_version  # an empty one is unknown, not new


def hides(mutes: Mutes, item: Item) -> bool:
    mute = mutes.by_key.get(item.key) if item.key else None
    return mute is not None and not _has_moved_on(item.version, mute.version)


def muted_since(mutes: Mutes, item: Item, at: dt.datetime) -> bool:
    """Whether the item is hidden by a mute made at or after `at`. The page of a brief made then shows such an
    item checked off, not hidden, so that it can be unchecked."""
    mute = mutes.by_key.get(item.key) if item.key else None
    return mute is not None and hides(mutes, item) and mute.muted_at >= at


def mute(mutes: Mutes, item: Item, now: dt.datetime) -> Mutes:
    if hides(mutes, item):
        return mutes  # already hidden; a mute for an older version is replaced below, with a new number
    number = mutes.last_number + 1
    return Mutes(
        {
            **mutes.by_key,
            item.key: Mute(item.key, item.version, item.title, muted_at=now, seen_at=now, number=number),
        },
        number,
    )


def unmute(mutes: Mutes, numbers: ty.Collection[int]) -> Mutes:
    return mutes._replace(by_key={k: m for k, m in mutes.by_key.items() if m.number not in numbers})


def _items(brief: Brief) -> list[Item]:
    sections = (brief.slack, brief.email, brief.github, brief.dont_forget)
    return [item for section in sections if section for item in section.items]


def with_unique_keys(brief: Brief) -> Brief:
    """Takes the key from items that share one, such as two asks in one message, so that muting one can't hide
    the other. They can't be muted then."""
    n_by_key = collections.Counter(item.key for item in _items(brief))

    def unique(section: Section) -> Section:
        items = tuple(
            item if n_by_key[item.key] == 1 else dataclasses.replace(item, key="") for item in section.items
        )
        return dataclasses.replace(section, items=items)

    return dataclasses.replace(
        brief,
        slack=unique(brief.slack) if brief.slack else None,
        email=unique(brief.email) if brief.email else None,
        github=unique(brief.github) if brief.github else None,
        dont_forget=unique(brief.dont_forget),
    )


def kept(mutes: Mutes, brief: Brief) -> Mutes:
    """The mutes after a new brief: those whose item moved on end, those it has are seen again, and those
    whose item has been gone for long end too."""
    version_by_key = {item.key: item.version for item in _items(brief) if item.key}
    by_key = {
        key: dataclasses.replace(mute, seen_at=brief.made_at) if key in version_by_key else mute
        for key, mute in mutes.by_key.items()
        if not _has_moved_on(version_by_key.get(key, ""), mute.version)
        and (key in version_by_key or brief.made_at - mute.seen_at < _FORGET_AFTER)
    }
    return mutes._replace(by_key=by_key)
