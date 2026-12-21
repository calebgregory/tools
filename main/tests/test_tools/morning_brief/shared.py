import datetime as dt
import html
import re
import typing as ty

from tools.morning_brief.model import Brief, Day, Meeting, Section

MADE_AT: ty.Final = dt.datetime(2026, 12, 17, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=-5)))


def meeting(title: str, start: str, end: str) -> Meeting:
    starts, ends = (
        dt.datetime.combine(MADE_AT.date(), dt.time.fromisoformat(clock), MADE_AT.tzinfo)
        for clock in (start, end)
    )
    return Meeting(title, starts, ends, "https://outlook.office365.com/owa/?itemid=1")


def titles(page_html: str, *, checked: bool) -> list[str]:
    """The titles of the items a page shows, checked off or not."""
    items = re.findall(
        r'<li( class="checked")?>\s*(?:<input [^>]*>\s*)?<span class="n">\d+</span>\s*'
        r'<div class="title">(?:<a [^>]*>)?(.*?)(?:</a>)?</div>',
        page_html,
        re.DOTALL,
    )
    return [html.unescape(title) for is_checked, title in items if bool(is_checked) == checked]


def brief(**overrides: ty.Any) -> Brief:
    fields: dict[str, ty.Any] = {
        "made_at": MADE_AT,
        "headline": "A quiet day.",
        "day": Day(),
        "slack": Section("Slack"),
        "email": Section("Email"),
        "github": Section("GitHub"),
        "dont_forget": Section("Don’t forget"),
    }
    return Brief(**{**fields, **overrides})
