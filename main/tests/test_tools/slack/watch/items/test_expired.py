import datetime as dt

from tools.slack.watch import items

from .shared import NOON, item


def test_only_know_about_items_expire_after_a_week() -> None:
    week_old = NOON - dt.timedelta(days=7, seconds=1)
    old_know_about, old_speak_into = item(kind="know_about", at=week_old), item(at=week_old)
    new_know_about = item(kind="know_about", at=NOON - dt.timedelta(days=6))

    after = items.expired([old_know_about, old_speak_into, new_know_about], NOON)

    assert [i.state for i in after] == ["dismissed", "open", "open"]
