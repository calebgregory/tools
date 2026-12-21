"""Draw a brief as one HTML file that needs nothing from the network."""

import base64
import datetime as dt
import functools
import math
import re
import typing as ty
from pathlib import Path

import jinja2

from tools.morning_brief import links
from tools.morning_brief.model import Brief, Item, Meeting, Section
from tools.morning_brief.mutes import NONE as mutes_none
from tools.morning_brief.mutes import Mutes, muted_since
from tools.morning_brief.mutes import hides as mute_hides

_HERE: ty.Final = Path(__file__).parent
_FONT: ty.Final = _HERE / "assets/fraunces-latin-600-normal.woff2"

_WIDTH: ty.Final = 920
_BASELINE: ty.Final = 112
_HEIGHT_PER_MEETING: ty.Final = 46
_TALLEST: ty.Final = 100
_STEP: ty.Final = dt.timedelta(minutes=4)
_SLOPE_MINUTES: ty.Final = 9
_FIRST_HOUR, _LAST_HOUR = 8, 18


class _Hour(ty.NamedTuple):
    x: float
    label: str


class _Dot(ty.NamedTuple):
    x: float
    y: float
    overlaps: bool


class _Curve(ty.NamedTuple):
    path: str
    hours: list[_Hour]
    dots: list[_Dot]


def _load(at: dt.datetime, meetings: ty.Iterable[Meeting]) -> float:
    """About how many meetings the user is in at this time, with soft edges so the curve has no corners."""

    def past(moment: dt.datetime) -> float:
        minutes = (at - moment).total_seconds() / 60 / _SLOPE_MINUTES
        return 1 / (1 + math.exp(-max(-40.0, min(40.0, minutes))))

    return sum(past(m.start) - past(m.end) for m in meetings)


def _y(load: float) -> float:
    return round(_BASELINE - min(_TALLEST, load * _HEIGHT_PER_MEETING), 1)


def overlapping(meetings: ty.Sequence[Meeting]) -> list[bool]:
    """For each meeting, whether it shares time with another."""
    return [
        any(m.start < other.end and other.start < m.end for j, other in enumerate(meetings) if j != i)
        for i, m in enumerate(meetings)
    ]


def _curve(made_at: dt.datetime, meetings: ty.Sequence[Meeting]) -> _Curve:
    midnight = made_at.replace(hour=0, minute=0, second=0, microsecond=0)
    first_hour = min([_FIRST_HOUR, *(m.start.hour for m in meetings)])
    last_hour = max([_LAST_HOUR, *(math.ceil((m.end - midnight).total_seconds() / 3600) for m in meetings)])
    starts, ends = midnight + dt.timedelta(hours=first_hour), midnight + dt.timedelta(hours=last_hour)

    def x(at: dt.datetime) -> float:
        return round(_WIDTH * ((at - starts) / (ends - starts)), 1)

    times = [starts + i * _STEP for i in range(int((ends - starts) / _STEP) + 1)]
    points = [f"{x(at)} {_y(_load(at, meetings))}" for at in times]
    middles = [m.start + (m.end - m.start) / 2 for m in meetings]
    return _Curve(
        path="M" + " L".join(points),
        hours=[
            _Hour(x(midnight + dt.timedelta(hours=hour)), str((hour - 1) % 12 + 1))
            for hour in range(first_hour + 1, last_hour)
        ],
        dots=[
            _Dot(x(at), _y(_load(at, meetings)), overlaps)
            for at, overlaps in zip(middles, overlapping(meetings), strict=True)
        ],
    )


@functools.cache
def _template() -> jinja2.Template:
    environment = jinja2.Environment(
        loader=jinja2.FileSystemLoader(_HERE),
        autoescape=True,
        undefined=jinja2.StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.filters["allowed"] = links.allowed
    return environment.get_template("page.html.j2")


class _Entry(ty.NamedTuple):
    number: int
    item: Item
    checked: bool


class _Shown(ty.NamedTuple):
    section: Section
    entries: list[_Entry]
    n_more: int


_MADE_AT: ty.Final = re.compile(r'<meta name="brief-made-at" content="([^"]+)">')


def made_at(html: str) -> dt.datetime | None:
    """When the brief that a page shows was made. The page carries it, so the two can't disagree."""
    found = _MADE_AT.search(html)
    return dt.datetime.fromisoformat(found[1]) if found else None


def numbered(brief: Brief) -> dict[int, Item]:
    """Every item of a brief, numbered down the page in reading order. The numbers belong to the brief, so
    that neither a mute nor the limit per section changes which item a number names."""
    sections = [s for s in (brief.slack, brief.email, brief.github, brief.dont_forget) if s]
    return dict(enumerate((item for section in sections for item in section.items), 1))


def _is_hidden(mutes: Mutes, item: Item, made_at: dt.datetime) -> bool:
    return mute_hides(mutes, item) and not muted_since(mutes, item, made_at)


def _shown(brief: Brief, *, items_per_category: int, mutes: Mutes) -> list[_Shown]:
    number_by_item = {id(item): n for n, item in numbered(brief).items()}
    shown = []
    for section in (s for s in (brief.slack, brief.email, brief.github, brief.dont_forget) if s):
        visible = [item for item in section.items if not _is_hidden(mutes, item, brief.made_at)]
        entries = [
            _Entry(number_by_item[id(item)], item, muted_since(mutes, item, brief.made_at))
            for item in visible[:items_per_category]
        ]
        shown.append(_Shown(section, entries, len(visible) - len(entries)))
    return shown


def render(brief: Brief, *, items_per_category: int, mutes: Mutes | None = None) -> str:
    mutes = mutes or mutes_none
    meetings = brief.day.meetings if brief.day else ()
    shown = {
        each.section.title: each
        for each in _shown(brief, items_per_category=items_per_category, mutes=mutes)
    }
    columns = ((brief.slack, brief.email), (brief.github, brief.dont_forget))
    hidden = [
        item
        for each in shown.values()
        for item in each.section.items
        if _is_hidden(mutes, item, brief.made_at)
    ]
    return _template().render(
        brief=brief,
        columns=[[shown[section.title] for section in column if section] for column in columns],
        n_muted=len(hidden),
        curve=_curve(brief.made_at, meetings),
        meetings=list(zip(meetings, overlapping(meetings), strict=True)),
        width=_WIDTH,
        baseline=_BASELINE,
        font=base64.b64encode(_FONT.read_bytes()).decode(),
    )
