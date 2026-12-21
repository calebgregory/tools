import datetime as dt
from pathlib import Path

import pytest
from tools.morning_brief import mutes
from tools.morning_brief.model import Item, Section

from .shared import MADE_AT, brief

_CHECK = Item("Fix: a check", "d", key="mine:pr/1", version="Fix:a1")
_REPLY = Item("Answer Ana", "d", key="slack:C1/1.0", version=f"{mutes.ORDERED}1700000000.000200")


def test_a_mute_hides_an_item_until_its_version_changes() -> None:
    muted = mutes.mute(mutes.NONE, _CHECK, MADE_AT)

    assert mutes.hides(muted, _CHECK)
    assert not mutes.hides(muted, Item("Fix: a check", "d", key="mine:pr/1", version="Fix:b2"))
    assert not mutes.hides(muted, Item("Other", "d", key="mine:pr/2", version="Fix:a1"))
    assert not mutes.hides(mutes.mute(mutes.NONE, Item("x", "d"), MADE_AT), Item("x", "d"))


def test_mutes_survive_a_round_trip(tmp_path: Path) -> None:
    muted = mutes.mute(mutes.NONE, _CHECK, MADE_AT)
    path = mutes.path(tmp_path)

    path.write_text(mutes.to_json(muted))

    assert mutes.load(path) == muted
    assert mutes.load(tmp_path / "nothing.json") == mutes.NONE


@pytest.mark.parametrize(
    ("newest_reply", "hides"),
    [("1700000000.000200", True), ("1700000000.000100", True), ("", True), ("1700000000.000300", False)],
    ids=["the same", "a run that saw less", "unknown", "a later reply"],
)
def test_a_thread_brings_its_item_back_only_with_a_later_reply(newest_reply: str, hides: bool) -> None:
    version = f"{mutes.ORDERED}{newest_reply}" if newest_reply else ""

    assert (
        mutes.hides(
            mutes.mute(mutes.NONE, _REPLY, MADE_AT), Item("x", "d", key=_REPLY.key, version=version)
        )
        is hides
    )


def test_items_that_share_a_key_cannot_be_muted() -> None:
    two_asks = (Item("Book a room", "d", key="slack:C1/1.0"), Item("Invite Ana", "d", key="slack:C1/1.0"))

    keyed = mutes.with_unique_keys(
        brief(slack=Section("Slack", two_asks), github=Section("GitHub", (_CHECK,)))
    )

    assert keyed.slack is not None and [item.key for item in keyed.slack.items] == ["", ""]
    assert keyed.github is not None and keyed.github.items == (_CHECK,)


def test_an_old_mute_counts_from_when_its_item_was_last_seen() -> None:
    long_ago = MADE_AT - dt.timedelta(days=100)
    muted = mutes.mute(mutes.NONE, _CHECK, long_ago)

    seen = mutes.kept(
        muted, brief(made_at=MADE_AT - dt.timedelta(days=1), github=Section("GitHub", (_CHECK,)))
    )
    missed_a_day = mutes.kept(seen, brief())
    gone = mutes.kept(muted, brief())

    assert missed_a_day.by_key.keys() == {_CHECK.key} and gone.by_key == {}


def test_a_new_brief_ends_the_mutes_whose_item_moved_on_or_has_long_been_gone() -> None:
    gone_long = Item("Old", "d", key="todo:old", version="")
    gone_lately = Item("Done", "d", key="todo:done", version="")
    muted = mutes.mute(mutes.NONE, _CHECK, MADE_AT)
    muted = mutes.mute(muted, gone_long, MADE_AT - dt.timedelta(days=91))
    muted = mutes.mute(muted, gone_lately, MADE_AT - dt.timedelta(days=3))
    pushed = Item("Fix: a check", "d", key="mine:pr/1", version="Fix:b2")

    stays = mutes.kept(muted, brief(github=Section("GitHub", (_CHECK,))))
    moved_on = mutes.kept(muted, brief(github=Section("GitHub", (pushed,))))

    assert stays.by_key.keys() == {"mine:pr/1", "todo:done"}
    assert moved_on.by_key.keys() == {"todo:done"}


def test_a_mute_keeps_its_number_and_no_number_is_given_twice() -> None:
    first, second = Item("A", "d", key="a"), Item("B", "d", key="b")
    muted = mutes.mute(mutes.mute(mutes.NONE, first, MADE_AT), second, MADE_AT)

    after = mutes.mute(mutes.unmute(muted, [1]), Item("C", "d", key="c"), MADE_AT)

    assert {m.key: m.number for m in after.by_key.values()} == {"b": 2, "c": 3}
    assert mutes.mute(after, second, MADE_AT) == after  # muting again changes nothing


def test_muting_an_item_that_moved_on_replaces_its_old_mute() -> None:
    old = mutes.mute(mutes.NONE, _CHECK, MADE_AT)
    pushed = Item("Fix: a check", "d", key=_CHECK.key, version="Fix:b2")

    renewed = mutes.mute(old, pushed, MADE_AT)

    assert mutes.hides(renewed, pushed)
    assert [(m.version, m.number) for m in renewed.by_key.values()] == [("Fix:b2", 2)]
