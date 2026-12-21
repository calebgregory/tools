import dataclasses
import datetime as dt
import json
import re
import shutil
import subprocess
import time
import typing as ty

import pytest
from tools.morning_brief import model, mutes, page
from tools.morning_brief.model import Day, Item, Meeting, Section, Settled

from .shared import MADE_AT, brief, meeting, titles


def test_a_saved_brief_draws_the_same_page() -> None:
    original = brief(
        day=Day((meeting("Planning", "10:30", "11:00"),)),
        slack=Section(
            "Slack", (Item("t", "d", "https://a.slack.com/archives/C1/p1", due_today=True),), notes=("n",)
        ),
        settled=(Settled("s", "e"),),
        cost_usd=0.5,
    )

    restored = model.from_json(model.to_json(original))

    assert restored == original
    assert page.render(restored, items_per_category=5) == page.render(original, items_per_category=5)


def test_text_from_other_people_cannot_become_markup() -> None:
    html = page.render(
        brief(slack=Section("Slack", (Item("<script>x</script>", "<b>"),))), items_per_category=5
    )

    assert "<script>x" not in html
    assert "&lt;script&gt;" in html


def test_a_failed_source_does_not_look_empty() -> None:
    html = page.render(brief(slack=Section("Slack", failure="no sign-in")), items_per_category=5)

    assert "This couldn't be read at 9:00: no sign-in." in html
    assert html.count("Nothing needs you here.") == 3


def test_a_partly_read_source_with_nothing_found_does_not_look_empty() -> None:
    partly_read = Section("Email", incomplete="Not all of your inbox could be read.")

    html = page.render(
        brief(email=partly_read, day=Day(incomplete="More may exist.")), items_per_category=5
    )

    assert html.count("Nothing found in what was read.") == 1
    assert html.count("Nothing needs you here.") == 3
    assert "Not all of your inbox could be read." in html
    assert "No meetings today." not in html and "More may exist." in html


def test_a_saved_link_is_checked_again_when_the_page_is_drawn() -> None:
    items = (Item("bad", "d", "javascript:alert(1)"), Item("good", "d", "https://github.com/a/b/pull/1"))
    planning = dataclasses.replace(meeting("Planning", "10:00", "11:00"), link="https://evil.example/")

    html = page.render(brief(github=Section("GitHub", items), day=Day((planning,))), items_per_category=5)

    assert "javascript:" not in html and "evil.example" not in html
    assert '<a href="https://github.com/a/b/pull/1">good</a>' in html


def test_says_how_many_items_are_past_the_limit() -> None:
    items = tuple(Item(f"item {n}", "d") for n in range(5))

    html = page.render(brief(github=Section("GitHub", items)), items_per_category=2)

    assert "item 1" in html and "item 2" not in html
    assert "And 3 more." in html


def test_marks_meetings_that_share_time() -> None:
    meetings = [
        meeting("a", "10:00", "11:00"),
        meeting("b", "11:00", "12:00"),
        meeting("c", "11:30", "12:30"),
    ]

    assert page.overlapping(meetings) == [False, True, True]


def test_the_day_widens_for_an_early_or_late_meeting() -> None:
    usual = page._curve(MADE_AT, [])
    wide = page._curve(MADE_AT, [meeting("early", "06:30", "07:00"), meeting("late", "19:30", "20:15")])

    assert [usual.hours[0].label, usual.hours[-1].label] == ["9", "5"]
    assert [wide.hours[0].label, wide.hours[-1].label] == ["7", "8"]
    assert len(wide.busy) == 2


def test_sources_left_out_of_the_settings_are_left_off_the_page() -> None:
    original = brief(day=None, slack=None, email=None, github=None)

    restored = model.from_json(model.to_json(original))
    html = page.render(restored, items_per_category=5)

    assert restored == original
    assert "Don’t forget" in html
    assert not any(text in html for text in ("Slack", "Email", "GitHub", "<svg", "No meetings"))


def test_an_item_keeps_its_number_whatever_is_muted_or_shown() -> None:
    def item(name: str) -> Item:
        return Item(name, "d", key=name, version="1")

    shown = brief(
        slack=Section("Slack", (item("s1"), item("s2"))),
        github=Section("GitHub", (item("g1"), item("g2"), item("g3"))),
        dont_forget=Section("Don’t forget", (item("d1"),)),
    )
    muted = mutes.mute(mutes.NONE, item("g1"), MADE_AT - dt.timedelta(days=1))

    html = page.render(shown, items_per_category=2, mutes=muted)

    assert {n: i.title for n, i in page.numbered(shown).items()} == {
        1: "s1", 2: "s2", 3: "g1", 4: "g2", 5: "g3", 6: "d1"
    }  # fmt: skip
    assert '<span class="n">4</span>' in html and '<span class="n">5</span>' in html
    assert ">g1<" not in html and "And 1 more" not in html and "1 muted" in html
    assert '<span class="n">5</span>' not in page.render(shown, items_per_category=1, mutes=muted)


def test_an_item_muted_since_the_brief_was_made_shows_checked_off() -> None:
    def item(name: str) -> Item:
        return Item(name, "d", key=name, version="1")

    shown = brief(
        github=Section("GitHub", (item("yesterday's"), item("today's"), item("open"), item("more")))
    )
    muted = mutes.mute(mutes.NONE, item("yesterday's"), MADE_AT - dt.timedelta(minutes=1))
    muted = mutes.mute(muted, item("today's"), MADE_AT + dt.timedelta(minutes=1))

    html = page.render(shown, items_per_category=2, mutes=muted)

    assert titles(html, checked=True) == ["today's"]
    assert titles(html, checked=False) == ["open"]
    assert "And 1 more" in html and "1 muted" in html


def test_an_item_that_cannot_be_muted_has_no_checkbox() -> None:
    shown = brief(github=Section("GitHub", (Item("keyed", "d", key="k"), Item("unkeyed", "d"))))

    html = page.render(shown, items_per_category=5)

    assert html.count('<input type="checkbox"') == 1 and 'data-n="1"' in html
    assert '<meta name="brief-token" content="">' in html  # the server fills it in


@pytest.fixture
def in_new_york(monkeypatch: pytest.MonkeyPatch) -> ty.Iterator[None]:
    """The curve is drawn in this machine's time zone."""
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.usefixtures("in_new_york")
def test_a_brief_made_before_a_clock_change_draws_the_day_after_it() -> None:
    """The clocks went back at 2:00 on November 1, after the brief was made at 0:30."""
    before_the_change = dt.datetime(2026, 11, 1, 0, 30, tzinfo=dt.timezone(dt.timedelta(hours=-4)))

    curve = page._curve(before_the_change, [])

    assert [curve.starts.isoformat(), curve.ends.isoformat()] == [
        "2026-11-01T08:00:00-05:00",
        "2026-11-01T18:00:00-05:00",
    ]
    assert curve.hours[0] == page._Hour(92.0, "9")


@pytest.mark.usefixtures("in_new_york")
def test_the_curve_carries_its_edges_for_the_dot_for_now() -> None:
    html = page.render(brief(day=Day((meeting("standup", "10:00", "10:30"),))), items_per_category=5)

    assert 'data-starts="2026-12-17T08:00:00-05:00" data-ends="2026-12-17T18:00:00-05:00"' in html
    assert '<circle class="now"' in html


_STAND_IN_FOR_THE_BROWSER: ty.Final = """
const {script, now, page} = JSON.parse(require("fs").readFileSync(0, "utf8"));
const attributes = {};
const underway = new Set();
const dot = {setAttribute: (name, value) => { attributes[name] = value; }};
const meetings = page.busy.map((dataset) => ({
  dataset,
  classList: {toggle: (name, on) => { if (on) underway.add(dataset.starts); else underway.delete(dataset.starts); }},
}));
const svg = {
  dataset: {starts: page.starts, ends: page.ends},
  viewBox: {baseVal: {width: page.width}},
  querySelector: (selector) => (selector === ".ridge" ? {getAttribute: () => page.path} : dot),
  querySelectorAll: () => meetings,
  insertBefore: () => {},
};
globalThis.document = {querySelector: () => svg, addEventListener: () => {}, hidden: false};
globalThis.setInterval = () => 0;
Date.now = () => Date.parse(now);
eval(script);
console.log(JSON.stringify({dot: attributes, underway: [...underway]}));
"""


def _points(path: str) -> dict[float, float]:
    return {float(x): float(y) for x, y in (point.split(" ") for point in path[1:].split(" L"))}


class _Placed(ty.NamedTuple):
    dot: dict[str, str]
    underway: list[str]
    """The starts of the meetings drawn in clay."""


def _place_now(html: str, now: str) -> _Placed:
    """Runs the page's script for now in node, with a small stand-in for the browser."""
    edges = re.search(r'<svg [^>]*data-starts="([^"]+)" data-ends="([^"]+)"', html)
    path = re.search(r'<path class="ridge" d="([^"]+)"', html)
    script = re.search(r'<script id="place-now">(.*?)</script>', html, re.DOTALL)
    assert edges and path and script
    busy = [
        {"starts": starts, "ends": ends}
        for starts, ends in re.findall(
            r'<path class="busy" [^>]*data-starts="([^"]+)" data-ends="([^"]+)"', html
        )
    ]
    on_the_page = {
        "starts": edges[1],
        "ends": edges[2],
        "path": path[1],
        "width": page._WIDTH,
        "busy": busy,
    }
    placed = subprocess.run(
        ["node", "-e", _STAND_IN_FOR_THE_BROWSER],
        input=json.dumps({"script": script[1], "now": now, "page": on_the_page}),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return _Placed(**json.loads(placed.stdout))


_NEEDS_NODE: ty.Final = pytest.mark.skipif(
    shutil.which("node") is None, reason="needs node to run the page's script"
)


@_NEEDS_NODE
@pytest.mark.usefixtures("in_new_york")
def test_the_dot_for_now_sits_on_the_line_between_samples() -> None:
    """At 10:02, halfway between the samples at 10:00 and 10:04, on the steep start of a meeting."""
    html = page.render(brief(day=Day((meeting("standup", "10:00", "11:00"),))), items_per_category=5)
    path = re.search(r'<path class="ridge" d="([^"]+)"', html)
    assert path
    ten, ten_past_four = _points(path[1])[184.0], _points(path[1])[190.1]

    placed = _place_now(html, "2026-12-17T10:02:00-05:00")

    assert ten != ten_past_four
    assert placed.dot == {"cx": "187.1", "cy": f"{(ten + ten_past_four) / 2:.1f}", "visibility": "visible"}


@_NEEDS_NODE
@pytest.mark.usefixtures("in_new_york")
def test_a_meeting_under_way_is_drawn_in_clay() -> None:
    meetings = (meeting("standup", "10:00", "10:30"), meeting("planning", "10:30", "11:30"))
    html = page.render(brief(day=Day(meetings)), items_per_category=5)

    at_the_change = _place_now(html, "2026-12-17T10:30:00-05:00")
    after_both = _place_now(html, "2026-12-17T11:30:00-05:00")

    assert at_the_change.underway == ["2026-12-17T10:30:00-05:00"]
    assert after_both.underway == []


@pytest.mark.usefixtures("in_new_york")
def test_an_hour_the_clocks_skip_has_no_label() -> None:
    """The clocks went forward from 2:00 to 3:00 on March 8, during the early meeting's day."""
    early = dt.datetime(2026, 3, 8, 1, 0, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
    made_at = dt.datetime(2026, 3, 8, 0, 30, tzinfo=dt.timezone(dt.timedelta(hours=-5)))

    curve = page._curve(made_at, [Meeting("early", early, early + dt.timedelta(minutes=30), "")])

    labels = [hour.label for hour in curve.hours]
    assert labels[:3] == ["3", "4", "5"]
    assert [hour.x for hour in curve.hours] == sorted({hour.x for hour in curve.hours})


@pytest.mark.usefixtures("in_new_york")
def test_a_brief_drawn_again_in_another_time_zone_keeps_its_date() -> None:
    """Made at 0:30 in New York; drawn again in Los Angeles, where it was still the day before. Its meeting
    at 10:00 in New York is listed and drawn at 7:00, the time there."""
    made_at = dt.datetime(2026, 12, 17, 0, 30, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
    saved = model.from_json(
        model.to_json(brief(made_at=made_at, day=Day((meeting("standup", "10:00", "11:00"),))))
    )

    with pytest.MonkeyPatch.context() as in_los_angeles:
        in_los_angeles.setenv("TZ", "America/Los_Angeles")
        time.tzset()
        html = page.render(saved, items_per_category=5)
    time.tzset()

    assert "Thursday · December 17 2026" in html
    assert 'data-starts="2026-12-17T07:00:00-08:00"' in html
    assert '<time>7:00</time><a href="https://outlook.office365.com/owa/?itemid=1">standup</a>' in html


@pytest.mark.usefixtures("in_new_york")
def test_a_meeting_is_drawn_in_ink_from_its_start_to_its_end() -> None:
    standup = meeting("standup", "10:30", "11:00")

    curve = page._curve(MADE_AT, [standup])

    first, *_, last = curve.busy[0].path.removeprefix("M").split(" L")
    assert [first.split()[0], last.split()[0]] == ["230.0", "276.0"]  # of 10 hours from 8:00
    assert '<path class="busy" d="M230.0 ' in page.render(brief(day=Day((standup,))), items_per_category=5)


@pytest.mark.usefixtures("in_new_york")
def test_a_meeting_s_ink_lies_on_the_curve() -> None:
    """Overlapping meetings that start and end between the curve's samples, where the curve bends."""
    meetings = [
        meeting("planning", "10:01", "11:03"),
        meeting("aside", "10:22", "10:29"),
        meeting("reminder", "10:45", "10:45"),
    ]

    curve = page._curve(MADE_AT, meetings)

    on_the_curve = set(curve.path.removeprefix("M").split(" L"))
    assert all(set(busy.path.removeprefix("M").split(" L")) <= on_the_curve for busy in curve.busy)
