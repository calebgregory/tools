import datetime as dt
import json

from tools.slack.watch import items

from .shared import NOON, item


def test_the_brief_gets_open_items_and_whatever_changed_since() -> None:
    open_long_ago = item(link="https://x.slack.com/1", kind="know_about", at=NOON - dt.timedelta(days=3))
    settled_lately = item(link="https://x.slack.com/2", state="handled", reason="settled")
    closed_long_ago = item(link="https://x.slack.com/3", state="dismissed", at=NOON - dt.timedelta(days=3))

    out = json.loads(
        items.as_json([open_long_ago, settled_lately, closed_long_ago], NOON - dt.timedelta(hours=1), NOON)
    )

    assert out["last_checked_at"] == NOON.isoformat()
    assert [(i["permalink"], i["kind"], i["state"]) for i in out["items"]] == [
        ("https://x.slack.com/1", "know-about", "open"),
        ("https://x.slack.com/2", "speak-into", "handled"),
    ]
