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


class _Listed(ty.NamedTuple):
    meeting: Meeting
    starts: dt.datetime
    """In this machine's time zone, as the curve is drawn."""
    overlaps: bool


class _Busy(ty.NamedTuple):
    """A meeting's stretch of the curve, from its start to its end, drawn over the curve in ink. The page turns
    it clay while the meeting is under way."""

    path: str
    starts: dt.datetime
    ends: dt.datetime


class _Curve(ty.NamedTuple):
    path: str
    hours: list[_Hour]
    busy: list[_Busy]
    starts: dt.datetime
    ends: dt.datetime
    """The times at the curve's two edges, from which the page places the current time."""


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


def _local(day: dt.date, hour: int) -> dt.datetime:
    """That hour on the clock in this machine's time zone, with the offset in effect then, so that a day with a
    clock change is drawn right. An hour past 23 is on a later day."""
    return dt.datetime.combine(day + dt.timedelta(days=hour // 24), dt.time(hour % 24)).astimezone()


def _clock_hours_since(day: dt.date, at: dt.datetime) -> float:
    """The hour on the clock at `at`, counted from the start of `day`, so 25.5 is half past one the next day."""
    local = at.astimezone()
    return (local.date() - day).days * 24 + local.hour + local.minute / 60 + local.second / 3600


def _curve(made_at: dt.datetime, meetings: ty.Sequence[Meeting]) -> _Curve:
    day = made_at.date()  # the heading's date, even if the brief is drawn again in another time zone
    first_hour = min([_FIRST_HOUR, *(math.floor(_clock_hours_since(day, m.start)) for m in meetings)])
    last_hour = max([_LAST_HOUR, *(math.ceil(_clock_hours_since(day, m.end)) for m in meetings)])
    starts, ends = _local(day, first_hour), _local(day, last_hour)

    def x(at: dt.datetime) -> float:
        return round(_WIDTH * ((at - starts) / (ends - starts)), 1)

    def point(at: dt.datetime) -> str:
        return f"{x(at)} {_y(_load(at, meetings))}"

    # Every meeting's start and end is a point of the curve, so that its stretch in ink lies on it exactly.
    samples = [starts + i * _STEP for i in range(int((ends - starts) / _STEP) + 1)]
    times = sorted({*samples, *(m.start for m in meetings), *(m.end for m in meetings)})
    points = [point(at) for at in times]

    def busy(meeting: Meeting) -> _Busy:
        during = [point(at) for at in times if meeting.start <= at <= meeting.end]
        path = "M" + " L".join(during if len(during) > 1 else during * 2)  # a meeting of no length is a dot
        return _Busy(path, meeting.start, meeting.end)

    return _Curve(
        path="M" + " L".join(points),
        hours=[
            _Hour(x(_local(day, hour)), str((hour - 1) % 12 + 1))
            for hour in range(first_hour + 1, last_hour)
            if _local(day, hour).hour == hour % 24  # not an hour the clocks skipped
        ],
        busy=[busy(m) for m in meetings],
        starts=starts,
        ends=ends,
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
        meetings=[
            _Listed(meeting, meeting.start.astimezone(), overlaps)
            for meeting, overlaps in zip(meetings, overlapping(meetings), strict=True)
        ],
        made_at_here=brief.made_at.astimezone(),
        width=_WIDTH,
        baseline=_BASELINE,
        font=base64.b64encode(_FONT.read_bytes()).decode(),
    )
