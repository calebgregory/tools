"""Whether Claude read everything it was asked to, judged by its tool calls rather than by its word.

Each search we ask for is a chain of pages, and each page says where the next one starts. A search is read
only when one chain, with the same parameters throughout, runs from its first page to one that says it is
the last. Searches Claude adds of its own count for nothing.

Reading the searches isn't enough: an ask shows in a search, and whether it was settled shows in its thread.
So the thread of every message that mentions the user or was sent to them, every email a person sent them, and
the source of everything Claude reports have to have been opened too. Anything whose shape we don't know counts as unread.
"""

import datetime as dt
import json
import re
import typing as ty

from tools.claude import ToolCall
from tools.morning_brief import connectors, records

State = ty.Literal["read", "partly read", "unread"]


class Coverage(ty.NamedTuple):
    failure: str = ""
    """Why nothing from this source can be trusted to be there."""
    incomplete: str = ""
    """What may be missing from a source that was read in part."""


class Window(ty.NamedTuple):
    starts: dt.datetime
    ends: dt.datetime
    """The first moment after the window."""

    @property
    def slack_after(self) -> str:
        return f"after:{self.starts.date() - dt.timedelta(days=1)}"  # Slack leaves out the day it names


def window(first_day: dt.date, last_day: dt.date, zone: dt.tzinfo | None = None) -> Window:
    """Whole days in `zone`, or in this machine's zone."""

    def midnight(day: dt.date) -> dt.datetime:
        naive = dt.datetime.combine(day, dt.time())
        return naive.replace(tzinfo=zone) if zone else naive.astimezone()

    return Window(midnight(first_day), midnight(last_day + dt.timedelta(days=1)))


_DIVERTED: ty.Final = "<persisted-output>"
"""Claude Code puts a result over about 50 KB in a file that Claude can't read, with this in its place."""
_NEXT_CURSOR: ty.Final = re.compile(r"use cursor `(?P<cursor>[^`]+)`")
_LAST_PAGE: ty.Final = (
    "End of results - No more pages available.",
    "There are no more messages in this thread.",
)

_SLACK_DEFAULTS: ty.Final = {
    "limit": 20,
    "sort": "score",
    "sort_dir": "desc",
    "response_format": "detailed",
    "include_context": True,
}
"""What Slack's tool assumes. Claude may state a default on one page of a search and leave it out on the next."""
_SLACK_PRESENTATION: ty.Final = frozenset({*_SLACK_DEFAULTS, "max_context_length"})
_SLACK_PARTS: ty.Final = {
    "mention": "the messages that mention you",
    "to": "your direct messages",
    "from": "the messages you sent",
}
_EMAIL_FOLDERS: ty.Final = {"inbox": "your inbox", "sent items": "the mail you sent"}

AUTOMATIC_SENDERS: ty.Final = (
    "noreply",
    "no-reply",
    "donotreply",
    "do-not-reply",
    "notification",
    "mailer-daemon",
)
AUTOMATIC_SUBJECTS: ty.Final = ("Accepted:", "Declined:", "Tentative:", "Canceled:", "Automatic reply:")


class _Reading(ty.NamedTuple):
    state: State
    pages: list[ToolCall]
    """The pages of the chain, as far as it was read."""


_UNREAD: ty.Final = _Reading("unread", [])


def _was_seen(call: ToolCall) -> bool:
    return not call.failed and bool(call.texts) and not any(_DIVERTED in text for text in call.texts)


def _follow(
    pages: ty.Iterable[ToolCall], start_key: str, next_of: ty.Callable[[ToolCall], str | None]
) -> _Reading:
    """Walk from the page without a `start_key` to one whose `next_of` is None."""
    page_by_start = {str(page.input.get(start_key) or ""): page for page in pages if _was_seen(page)}
    chain: list[ToolCall] = []
    start: str | None = ""
    while start is not None:
        page = page_by_start.pop(start, None)  # popped, so a chain that loops ends too
        if page is None:
            return _Reading("partly read", chain) if chain else _UNREAD
        try:
            start = next_of(page)
        except (ValueError, KeyError, TypeError):
            return _Reading("partly read", chain)
        chain.append(page)
    return _Reading("read", chain)


def _read(
    calls: ty.Iterable[ToolCall],
    start_key: str,
    next_of: ty.Callable[[ToolCall], str | None],
    defaults: dict[str, ty.Any] | None = None,
) -> _Reading:
    """The fullest chain among `calls`. Two pages belong to one chain only if nothing but the start differs,
    since another limit, order or date would change which results each start leads to."""
    calls_by_search: dict[str, list[ToolCall]] = {}
    for call in calls:
        asked = {
            k: v
            for k, v in {**(defaults or {}), **call.input}.items()
            if k != start_key and v not in (None, "")
        }
        calls_by_search.setdefault(json.dumps(asked, sort_keys=True), []).append(call)
    readings = [_follow(pages, start_key, next_of) for pages in calls_by_search.values()]
    fullness: list[State] = ["unread", "partly read", "read"]
    return max(readings, key=lambda reading: fullness.index(reading.state), default=_UNREAD)


def _next_slack_page(page: ToolCall) -> str | None:
    info = json.loads("".join(page.texts))["pagination_info"].strip()
    if info in _LAST_PAGE:
        return None
    if found := _NEXT_CURSOR.search(info):
        return found["cursor"]
    raise records.UnknownShape("neither a next page nor an end")


def _next_search_page(page: ToolCall) -> str | None:
    records.slack_messages(page)  # raises unless every message on the page can be told apart
    return _next_slack_page(page)


def _next_outlook_page(page: records.OutlookPage) -> str | None:
    if page.has_unknown or page.total is None:
        raise records.UnknownShape("an Outlook page with something we don't know")
    return None if page.next_offset is None else str(page.next_offset)


def _slack_searches(
    tool_calls: ty.Iterable[ToolCall], window: Window, user_id: str, *, with_dms: bool
) -> dict[str, _Reading]:
    me, after = f"<@{user_id}>", window.slack_after
    where = {} if with_dms else {"channel_types": connectors.CHANNELS_ONLY}
    criteria_by_part: dict[str, dict[str, ty.Any]] = {
        "mention": {"keywords": [me], "filters": after, **where},
        **({"to": {"filters": f"to:{me} {after}", "channel_types": "im,mpim"}} if with_dms else {}),
        "from": {"filters": f"from:{me} {after}", **where},
    }

    def criteria(call: ToolCall) -> dict[str, ty.Any]:
        ignored = {*_SLACK_PRESENTATION, "cursor"}
        return {k: v for k, v in call.input.items() if k not in ignored and v not in (None, "", [])}

    searches = [call for call in tool_calls if call.name == connectors.SLACK_SEARCH]
    return {
        part: _read(
            [call for call in searches if criteria(call) == asked],
            "cursor",
            _next_search_page,
            _SLACK_DEFAULTS,
        )
        for part, asked in criteria_by_part.items()
    }


def _instant(text: str) -> dt.datetime:
    moment = dt.datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=dt.UTC)  # as the Outlook tool reads it


def _outlook_search(
    tool_calls: ty.Iterable[ToolCall], tool: str, window: Window, criteria: dict[str, str]
) -> _Reading:
    def is_this_search(call: ToolCall) -> bool:
        asked = {
            k: v for k, v in call.input.items() if k not in ("limit", "offset") and v not in (None, "", "*")
        }
        try:
            starts = _instant(asked.pop("afterDateTime"))
            ends = _instant(asked.pop("beforeDateTime")) if "beforeDateTime" in asked else window.ends
        except (KeyError, ValueError, TypeError):
            return False
        covers = starts <= window.starts and ends >= window.ends
        return covers and {k: str(v).lower() for k, v in asked.items()} == criteria

    parse = records.email_page if tool == connectors.EMAIL_SEARCH else records.event_page
    reading = _read(
        [call for call in tool_calls if call.name == tool and is_this_search(call)],
        "offset",
        lambda call: _next_outlook_page(parse(call)),
    )
    pages = [parse(call) for call in reading.pages]
    n_accounted_for = sum(len(page.results) + page.n_withheld for page in pages)
    is_short = bool(pages) and n_accounted_for < (pages[-1].total or 0)
    return _Reading("partly read", reading.pages) if is_short else reading


def _thread_was_read(tool_calls: ty.Iterable[ToolCall], channel_id: str, thread_ts: str) -> bool:
    thread = {"channel_id": channel_id, "message_ts": thread_ts}
    pages = [
        call
        for call in tool_calls
        if call.name == connectors.SLACK_THREAD
        and {k: v for k, v in call.input.items() if k not in ("cursor", "limit", "response_format")}
        == thread
    ]
    return _read(pages, "cursor", _next_slack_page).state == "read"


def _is_automatic(email: records.Email) -> bool:
    address = email.sender.partition("@")[0].lower()
    return any(word in address for word in AUTOMATIC_SENDERS) or email.subject.startswith(
        AUTOMATIC_SUBJECTS
    )


def _found_slack(tool_calls: ty.Iterable[ToolCall]) -> dict[str, records.SlackMessage]:
    """Every message that any search returned, Claude's own searches included, or that a thread it opened
    holds, by its id."""
    calls = [call for call in tool_calls if _was_seen(call)]
    found: dict[str, records.SlackMessage] = {}
    for call in calls:
        if call.name == connectors.SLACK_SEARCH:
            try:
                found.update({message.id: message for message in records.slack_messages(call)})
            except records.UnknownShape:
                continue
    neighbor_by_channel = {message.channel_id: message for message in found.values()}
    in_threads = {
        message.id: message
        for call in calls
        if call.name == connectors.SLACK_THREAD
        and (neighbor := neighbor_by_channel.get(call.input.get("channel_id", "")))
        for message in records.thread_messages(call, neighbor)
    }
    return {**in_threads, **found}  # a search's record has the link Slack gave


def _found_email(tool_calls: ty.Iterable[ToolCall]) -> dict[str, records.Email]:
    return {
        email.uri: email
        for call in tool_calls
        if call.name == connectors.EMAIL_SEARCH and _was_seen(call)
        for email in records.emails(call)
    }


def slack_source(tool_calls: ty.Iterable[ToolCall], source_id: str) -> records.SlackMessage | None:
    return _found_slack(tool_calls).get(source_id)


def latest_in_thread(tool_calls: ty.Iterable[ToolCall], message: records.SlackMessage) -> str:
    """The time of the newest message seen in the thread of `message`, or of the message itself."""
    root = message.thread_ts or message.ts
    found = _found_slack(tool_calls).values()
    in_thread = [m.ts for m in found if m.channel_id == message.channel_id and root in (m.thread_ts, m.ts)]
    return max([message.ts, *in_thread])


def email_source(tool_calls: ty.Iterable[ToolCall], source_id: str) -> records.Email | None:
    return _found_email(tool_calls).get(source_id)


def _count(n: int, one: str, many: str) -> list[str]:
    return [f"{n} {one if n == 1 else many}"] if n else []


def _coverage(
    readings: dict[str, _Reading], names: dict[str, str], gaps: ty.Sequence[str] = ()
) -> Coverage:
    if all(reading.state == "unread" for reading in readings.values()):
        return Coverage(failure="Claude didn't finish its searches")
    not_read = [names[part] for part, reading in readings.items() if reading.state != "read"]
    reasons = [*([f"not all of {' and '.join(not_read)} could be read"] if not_read else []), *gaps]
    if not reasons:
        return Coverage()
    missing = ", and ".join(reasons)
    return Coverage(incomplete=f"{missing[:1].upper()}{missing[1:]}, so something may be missing.")


class Thread(ty.NamedTuple):
    channel_id: str
    thread_ts: str


def unread_threads(
    tool_calls: ty.Sequence[ToolCall],
    window: Window,
    *,
    user_id: str,
    source_ids: ty.Iterable[str],
    with_dms: bool,
) -> dict[Thread, str]:
    """The threads Claude still has to read, each with the id of a message in it that makes it matter."""
    searches = _slack_searches(tool_calls, window, user_id, with_dms=with_dms)
    received = [
        message
        for part in ("mention", "to")
        if part in searches
        for page in searches[part].pages
        for message in records.slack_messages(page)
        if message.author_id != user_id
    ]
    sources = [source for source_id in source_ids if (source := slack_source(tool_calls, source_id))]
    id_by_thread = {
        Thread(message.channel_id, message.thread_ts): message.id
        for message in (*received, *sources)
        if message.thread_ts
    }
    return {t: source_id for t, source_id in id_by_thread.items() if not _thread_was_read(tool_calls, *t)}


def _opened_emails(tool_calls: ty.Iterable[ToolCall]) -> set[str]:
    return {
        str(call.input.get("uri"))
        for call in tool_calls
        if call.name == connectors.OUTLOOK_READ and _was_seen(call)
    }


def still_unread(
    tool_calls: ty.Sequence[ToolCall], threads: ty.Iterable[Thread], emails: ty.Iterable[str]
) -> set[Thread | str]:
    """Which of these `tool_calls` by themselves didn't read to the end."""
    opened = _opened_emails(tool_calls)
    return {
        *(thread for thread in threads if not _thread_was_read(tool_calls, *thread)),
        *(uri for uri in emails if uri not in opened),
    }


def unopened_emails(
    tool_calls: ty.Sequence[ToolCall], window: Window, *, source_ids: ty.Iterable[str]
) -> list[str]:
    """The uris of the emails Claude still has to open."""
    inbox = _outlook_search(tool_calls, connectors.EMAIL_SEARCH, window, {"folderName": "inbox"})
    received = [email for page in inbox.pages for email in records.emails(page)]
    opened = _opened_emails(tool_calls)
    needed = [
        *(email.uri for email in received if not _is_automatic(email)),
        *(source_id for source_id in source_ids if email_source(tool_calls, source_id)),
    ]
    return [uri for uri in dict.fromkeys(needed) if uri not in opened]


def slack(
    tool_calls: ty.Sequence[ToolCall],
    window: Window,
    *,
    user_id: str,
    source_ids: ty.Collection[str],
    with_dms: bool,
) -> Coverage:
    """`source_ids` are the messages behind everything Claude reported, settled or not."""
    unread = unread_threads(tool_calls, window, user_id=user_id, source_ids=source_ids, with_dms=with_dms)
    n_unknown = sum(slack_source(tool_calls, source_id) is None for source_id in source_ids)
    gaps = [
        *_count(len(unread), "thread wasn't read", "threads weren't read"),
        *_count(n_unknown, "finding has no known message", "findings have no known message"),
    ]
    searches = _slack_searches(tool_calls, window, user_id, with_dms=with_dms)
    return _coverage(searches, _SLACK_PARTS, gaps)


def email(tool_calls: ty.Sequence[ToolCall], window: Window, *, source_ids: ty.Collection[str]) -> Coverage:
    """`source_ids` are the emails behind everything Claude reported, settled or not."""
    folders = {
        folder: _outlook_search(tool_calls, connectors.EMAIL_SEARCH, window, {"folderName": folder})
        for folder in _EMAIL_FOLDERS
    }
    n_unopened = len(unopened_emails(tool_calls, window, source_ids=source_ids))
    n_unknown = sum(email_source(tool_calls, source_id) is None for source_id in source_ids)
    gaps = [
        *_count(n_unopened, "email wasn't opened", "emails weren't opened"),
        *_count(n_unknown, "finding has no known email", "findings have no known email"),
    ]
    return _coverage(folders, _EMAIL_FOLDERS, gaps)


def calendar(tool_calls: ty.Sequence[ToolCall], window: Window) -> Coverage:
    events = _outlook_search(tool_calls, connectors.CALENDAR_SEARCH, window, {})
    return _coverage({"all": events}, {"all": "your calendar"})
