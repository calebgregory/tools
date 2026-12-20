"""Which links may appear on the page. A message can contain a link to anywhere, so all others are refused."""

import re
import typing as ty
import urllib.parse

_PRINTABLE: ty.Final = re.compile(r"[!-~]+")
_SLACK_PATH: ty.Final = re.compile(
    r"/archives/(?P<channel>[A-Z0-9]+)/p(?P<seconds>\d{10})(?P<fraction>\d{6})"
)
_SLACK_TS: ty.Final = re.compile(r"\d{10}\.\d{6}")
_GITHUB_PATH: ty.Final = re.compile(r"/[\w.-]+/[\w.-]+/(?:pull|issues)/\d+")


class SlackPlace(ty.NamedTuple):
    channel_id: str
    ts: str
    thread_ts: str
    """The message that started the thread, or empty when the link doesn't name one."""


def _split(link: str) -> urllib.parse.SplitResult | None:
    try:
        url = urllib.parse.urlsplit(link)
        is_plain = bool(_PRINTABLE.fullmatch(link)) and url.port is None and "@" not in url.netloc
    except ValueError:
        return None
    return url if is_plain else None


def slack_place(link: str) -> SlackPlace | None:
    """The message a Slack permalink leads to, or nothing when it isn't one."""
    url = _split(link)
    if url is None or url.scheme != "https" or not (url.hostname or "").endswith(".slack.com"):
        return None
    path = _SLACK_PATH.fullmatch(url.path)
    if path is None:
        return None
    ts = f"{path['seconds']}.{path['fraction']}"
    [thread_ts] = urllib.parse.parse_qs(url.query).get("thread_ts", [""])[:1]
    is_known = not thread_ts or _SLACK_TS.fullmatch(thread_ts) is not None
    return SlackPlace(path["channel"], ts, thread_ts) if is_known else None


def slack_message_like(link: str, ts: str, thread_ts: str) -> str:
    """The permalink of another message in the channel that `link` leads to, in the form Slack gives them."""
    place = slack_place(link)
    if place is None:
        return ""
    host = urllib.parse.urlsplit(link).netloc
    path = f"/archives/{place.channel_id}/p{ts.replace('.', '')}"
    return f"https://{host}{path}?thread_ts={thread_ts}&cid={place.channel_id}"


def _is_outlook(url: urllib.parse.SplitResult) -> bool:
    return (
        url.scheme == "https" and url.hostname == "outlook.office365.com" and url.path.startswith("/owa/")
    )


def _is_github(url: urllib.parse.SplitResult) -> bool:
    is_item = _GITHUB_PATH.fullmatch(url.path) is not None
    return url.scheme == "https" and url.hostname == "github.com" and is_item


def _is_note(url: urllib.parse.SplitResult) -> bool:
    is_obsidian = url.scheme == "obsidian" and url.netloc == "open"
    return is_obsidian or (url.scheme == "file" and not url.netloc)


def outlook(link: str | None) -> str:
    url = _split(link or "")
    return link if link and url is not None and _is_outlook(url) else ""


def allowed(link: str) -> str:
    """`link` if it goes to one of the places a brief points at, otherwise nothing."""
    if slack_place(link):
        return link
    url = _split(link)
    is_known = url is not None and any(check(url) for check in (_is_outlook, _is_github, _is_note))
    return link if is_known else ""
