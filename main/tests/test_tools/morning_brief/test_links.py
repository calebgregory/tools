import pytest
from tools.morning_brief import links

_PERMALINK = "https://acme.slack.com/archives/C1/p1700000000000200"


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        (_PERMALINK, links.SlackPlace("C1", "1700000000.000200", "")),
        (
            f"{_PERMALINK}?thread_ts=1600000000.000001&cid=C1",
            links.SlackPlace("C1", "1700000000.000200", "1600000000.000001"),
        ),
        (f"{_PERMALINK}?thread_ts=x", None),
        ("https://acme.slack.com/archives/C1/p1", None),
    ],
    ids=["outside a thread", "in a thread", "a thread that isn't one", "no time"],
)
def test_a_permalink_says_which_message_and_thread(link: str, expected: links.SlackPlace | None) -> None:
    assert links.slack_place(link) == expected


@pytest.mark.parametrize(
    "link",
    [
        _PERMALINK,
        "https://outlook.office365.com/owa/?ItemID=AQ%3D&exvsurl=1",
        "https://github.com/a/b.c/pull/12",
        "https://github.com/a/b/issues/12",
        "obsidian://open?vault=notes&file=todo",
        "file:///notes/todo.md",
    ],
)
def test_allows_the_places_a_brief_points_at(link: str) -> None:
    assert links.allowed(link) == link


@pytest.mark.parametrize(
    "link",
    [
        "",
        "javascript:alert(1)",
        "data:text/html,x",
        _PERMALINK.replace("https:", "http:"),
        _PERMALINK.replace("slack.com", "slack.com.evil.example"),
        _PERMALINK.replace("acme.slack.com", "evilslack.com"),
        _PERMALINK.replace("slack.com", "slack.com@evil.example"),
        _PERMALINK.replace("slack.com", "slack.com:8443"),
        _PERMALINK.replace("slack.com", "slack.com:port"),
        "https://acme.slack.com/oauth/authorize",
        "https://outlook.office365.com/other",
        "https://github.com/login/oauth/authorize",
        "https://github.com/a/b/pull/1\njavascript:x",
        "obsidian://new?vault=notes&content=x",
        "file://server/share",
        "https://[bad",
    ],
)
def test_refuses_anywhere_else(link: str) -> None:
    assert links.allowed(link) == ""
