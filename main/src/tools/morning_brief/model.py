"""What a brief holds, and its JSON form, from which the page can be drawn again."""

import dataclasses
import datetime as dt
import json
import typing as ty


@dataclasses.dataclass(frozen=True)
class Item:
    title: str
    detail: str
    link: str = ""
    due_today: bool = False
    key: str = ""
    """Which thing this is, the same from one day to the next; empty when it can't be muted."""
    version: str = ""
    """Changes when something new happens on the thing, which ends a mute."""


@dataclasses.dataclass(frozen=True)
class Section:
    title: str
    items: tuple[Item, ...] = ()
    """Most important first."""
    failure: str = ""
    """Why the source couldn't be read, which is different from having nothing in it."""
    incomplete: str = ""
    """What may be missing, when only part of the source could be read."""
    notes: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Meeting:
    title: str
    start: dt.datetime
    end: dt.datetime
    link: str = ""


@dataclasses.dataclass(frozen=True)
class Day:
    meetings: tuple[Meeting, ...] = ()
    """In order of start."""
    failure: str = ""
    incomplete: str = ""


@dataclasses.dataclass(frozen=True)
class Settled:
    """Something that asked for the user, left out because it already happened."""

    title: str
    evidence: str


@dataclasses.dataclass(frozen=True)
class Brief:
    made_at: dt.datetime
    headline: str
    day: Day | None
    slack: Section | None
    email: Section | None
    github: Section | None
    """These are None when the user's settings leave the source out."""
    dont_forget: Section
    settled: tuple[Settled, ...] = ()
    """Not on the page; kept so a wrongly dropped item can be found."""
    cost_usd: float = 0.0


def to_json(brief: Brief) -> str:
    return json.dumps(
        dataclasses.asdict(brief), default=dt.datetime.isoformat, indent=2, ensure_ascii=False
    )


def _optional[T](read: ty.Callable[[dict[str, ty.Any]], T], data: dict[str, ty.Any] | None) -> T | None:
    return None if data is None else read(data)


def _section(data: dict[str, ty.Any]) -> Section:
    return Section(
        title=data["title"],
        items=tuple(Item(**item) for item in data["items"]),
        failure=data["failure"],
        incomplete=data["incomplete"],
        notes=tuple(data["notes"]),
    )


def _meeting(data: dict[str, ty.Any]) -> Meeting:
    return Meeting(
        title=data["title"],
        start=dt.datetime.fromisoformat(data["start"]),
        end=dt.datetime.fromisoformat(data["end"]),
        link=data["link"],
    )


def _day(data: dict[str, ty.Any]) -> Day:
    return Day(tuple(map(_meeting, data["meetings"])), data["failure"], data["incomplete"])


def from_json(text: str) -> Brief:
    data = json.loads(text)
    return Brief(
        made_at=dt.datetime.fromisoformat(data["made_at"]),
        headline=data["headline"],
        day=_optional(_day, data["day"]),
        slack=_optional(_section, data["slack"]),
        email=_optional(_section, data["email"]),
        github=_optional(_section, data["github"]),
        dont_forget=_section(data["dont_forget"]),
        settled=tuple(Settled(**settled) for settled in data["settled"]),
        cost_usd=data["cost_usd"],
    )
