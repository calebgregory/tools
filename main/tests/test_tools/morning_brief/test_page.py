import dataclasses
import datetime as dt

from tools.morning_brief import model, mutes, page
from tools.morning_brief.model import Day, Item, Section, Settled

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
    assert all(0 < dot.x < page._WIDTH for dot in wide.dots)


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
