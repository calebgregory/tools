"""The messages and emails that the searches found, read from the fields the tools themselves write.

Text inside a message can look like anything, so nothing here is read from it. Slack's tool puts "> " in
front of every line of a message, which keeps a message from starting a record or a field of its own.
"""

import datetime as dt
import json
import re
import typing as ty
import zoneinfo

from tools.claude import ToolCall
from tools.morning_brief import links

_RECORD: ty.Final = re.compile(r"^### Result \d+ of \d+$", re.MULTILINE)
_FIELD: ty.Final = re.compile(r"^(?P<name>[A-Z][\w ]*): (?P<value>.*?)\s*$", re.MULTILINE)
_ID: ty.Final = re.compile(r"\(ID: (?P<id>[A-Z0-9]+)\)(?:\s+\[BOT\])?$")
"""Slack's tool marks a message sent through an app as [BOT], also when a person wrote it."""
_LINK: ty.Final = re.compile(r"\[link\]\((?P<link>\S+)\)")
_THREAD_MESSAGE: ty.Final = re.compile(
    r"^From: .*\((?P<author>[A-Z0-9]+)\).*\nTime: .*\nMessage TS: (?P<ts>\d{10}\.\d{6})\s*$", re.MULTILINE
)
_NOTHING_FOUND: ty.Final = "No results found."
_WITHHELD: ty.Final = re.compile(r"(?P<n>\d+) e-mails? (?:was|were) left out of these results")
_SUMMARY_KEYS: ty.Final = ("totalResultCount", "moreResults", "nextOffset", "note")


class UnknownShape(ValueError):
    """A tool returned something this module can't read, so what it holds is unknown."""


class SlackMessage(ty.NamedTuple):
    channel_id: str
    ts: str
    thread_ts: str
    """The message that started its thread, or empty when it isn't in one and has no replies."""
    author_id: str
    link: str

    @property
    def id(self) -> str:
        return f"{self.channel_id}/{self.ts}"


class Email(ty.NamedTuple):
    uri: str
    sender: str
    subject: str
    link: str


def _slack_message(record: str) -> SlackMessage:
    header, _, _ = record.partition("\nText:")
    fields = {found["name"]: found["value"] for found in _FIELD.finditer(header)}
    try:
        channel, author = (_ID.search(fields[name]) for name in ("Channel", "From"))
        ts, link = fields["Message_ts"], _LINK.fullmatch(fields["Permalink"])
        has_replies = int(fields.get("Reply count", "0")) > 0
    except (KeyError, ValueError) as error:
        raise UnknownShape(f"a Slack message without a usable {error}") from None
    if channel is None or author is None or link is None:
        raise UnknownShape("a Slack message without its channel, author or link")
    place = links.slack_place(link["link"])
    if place is None or (place.channel_id, place.ts) != (channel["id"], ts):
        raise UnknownShape("a Slack link that doesn't lead to its message")
    return SlackMessage(
        channel["id"], ts, place.thread_ts or (ts if has_replies else ""), author["id"], link["link"]
    )


def slack_messages(page: ToolCall) -> list[SlackMessage]:
    """What a page of a detailed Slack search found. A concise one has no ids, so it can't be read."""
    try:
        results = str(json.loads("".join(page.texts))["results"])
    except (ValueError, KeyError, TypeError):
        raise UnknownShape("a Slack page that isn't the JSON we know") from None
    _, *records = _RECORD.split(results)
    if not records and _NOTHING_FOUND not in results:
        raise UnknownShape("a Slack page without message records")
    return [_slack_message(record) for record in records]


def thread_messages(page: ToolCall, neighbor: SlackMessage) -> list[SlackMessage]:
    """The messages on a page of a thread. They come without links, so each gets one made from that of
    `neighbor`, a message that a search found in the same channel."""
    try:
        text = str(json.loads("".join(page.texts))["messages"])
    except (ValueError, KeyError, TypeError):
        return []
    channel_id, thread_ts = page.input.get("channel_id"), page.input.get("message_ts")
    if channel_id != neighbor.channel_id or not isinstance(thread_ts, str):
        return []
    return [
        SlackMessage(
            channel_id,
            found["ts"],
            thread_ts,
            found["author"],
            links.slack_message_like(neighbor.link, found["ts"], thread_ts),
        )
        for found in _THREAD_MESSAGE.finditer(text)
    ]


class OutlookPage(ty.NamedTuple):
    results: list[dict[str, ty.Any]]
    """Those whose shape we know."""
    n_withheld: int
    """Results the tool says it left out on purpose, such as sign-in codes."""
    total: int | None
    """How many results the whole search has; None when the page doesn't say."""
    next_offset: int | None
    has_unknown: bool
    """Something on the page is neither a result nor a notice that we know."""


def moment(value: dict[str, str]) -> dt.datetime:
    """An Outlook time, in this machine's zone."""
    naive = dt.datetime.fromisoformat(value["dateTime"])
    return naive.replace(tzinfo=zoneinfo.ZoneInfo(value["timeZone"])).astimezone()


def _is_event(data: dict[str, ty.Any]) -> bool:
    try:
        return bool(data["id"]) and "subject" in data and moment(data["start"]) <= moment(data["end"])
    except (ValueError, KeyError, TypeError):  # an unknown time zone is a KeyError
        return False


def _is_email(data: dict[str, ty.Any]) -> bool:
    return bool(data.get("uri")) and "subject" in data and "sender" in data


def _outlook_page(page: ToolCall, is_result: ty.Callable[[dict[str, ty.Any]], bool]) -> OutlookPage:
    results, summaries, n_withheld, has_unknown = [], [], 0, False
    for text in page.texts:
        if withheld := _WITHHELD.match(text):
            n_withheld += int(withheld["n"])
            continue
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if isinstance(data, dict) and is_result(data):
            results.append(data)
        elif isinstance(data, dict) and _SUMMARY_KEYS[0] in data and data.keys() <= set(_SUMMARY_KEYS):
            summaries.append(data)
        else:
            has_unknown = True
    summary = summaries[0] if len(summaries) == 1 else {}
    return OutlookPage(
        results,
        n_withheld,
        total=summary.get("totalResultCount"),
        next_offset=summary.get("nextOffset") if summary.get("moreResults") else None,
        has_unknown=has_unknown or (bool(summary.get("moreResults")) and "nextOffset" not in summary),
    )


def event_page(page: ToolCall) -> OutlookPage:
    return _outlook_page(page, _is_event)


def email_page(page: ToolCall) -> OutlookPage:
    return _outlook_page(page, _is_email)


def emails(page: ToolCall) -> list[Email]:
    return [
        Email(data["uri"], data["sender"] or "", data["subject"] or "", links.outlook(data.get("webLink")))
        for data in email_page(page).results
    ]
