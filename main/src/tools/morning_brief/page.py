"""Draw a brief as one HTML file that needs nothing from the network."""

import base64
import datetime as dt
import functools
import math
import typing as ty
from pathlib import Path

import jinja2

from tools.morning_brief import links
from tools.morning_brief.model import Brief, Meeting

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


def render(brief: Brief, *, items_per_category: int) -> str:
    meetings = brief.day.meetings if brief.day else ()
    columns = ((brief.slack, brief.email), (brief.github, brief.dont_forget))
    return _template().render(
        brief=brief,
        limit=items_per_category,
        columns=[[section for section in column if section] for column in columns],
        curve=_curve(brief.made_at, meetings),
        meetings=list(zip(meetings, overlapping(meetings), strict=True)),
        width=_WIDTH,
        baseline=_BASELINE,
        font=base64.b64encode(_FONT.read_bytes()).decode(),
    )
