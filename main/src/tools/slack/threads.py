"""Slack threads as plain text, and the two ways to find which of them have messages in a period.

`search` finds replies in threads of any age, across every channel. `channel_roots` reads one channel
directly and sees only its top-level messages.
"""

import datetime as dt
import functools
import html
import re
import typing as ty
import urllib.parse

from tools.slack import api

_PAGE_SIZE: ty.Final = "200"
_SEARCH_PAGE_SIZE: ty.Final = 100
_SEARCH_MAX_PAGES: ty.Final = 100  # Slack's own limit
_NOT_CONVERSATION: ty.Final = frozenset(
    {
        "channel_join",
        "channel_leave",
        "channel_topic",
        "channel_purpose",
        "channel_name",
        "channel_archive",
        "tabbed_canvas_updated",
    }
)
_MENTION: ty.Final = re.compile(r"<([@#!])([^>|]+)(?:\|([^>]*))?>")
_LINK: ty.Final = re.compile(r"<(https?://[^>|]+)(?:\|([^>]*))?>")


def posted_at(ts: str) -> dt.datetime:
    return dt.datetime.fromtimestamp(float(ts)).astimezone()


class ThreadRef(ty.NamedTuple):
    channel_id: str
    root_ts: str


class Message(ty.NamedTuple):
    ts: str
    """Slack's fixed-width timestamp, which sorts correctly as a string."""
    user_id: str
    """Empty for a bot."""
    author: str
    text: str
    mentioned_user_ids: frozenset[str] = frozenset()

    @property
    def posted_at(self) -> dt.datetime:
        return posted_at(self.ts)


class Thread(ty.NamedTuple):
    ref: ThreadRef
    channel_name: str
    link: str
    messages: tuple[Message, ...]


class Channel(ty.NamedTuple):
    id: str
    name: str
    is_readable: bool
    """Slack says outright that it is a public channel and that the user is in it."""


class Found(ty.NamedTuple):
    thread_by_message: dict[tuple[str, str], ThreadRef]
    """Each message that matched, by channel ID and ts."""

    @property
    def refs(self) -> frozenset[ThreadRef]:
        return frozenset(self.thread_by_message.values())

    @property
    def messages(self) -> frozenset[tuple[str, str]]:
        return frozenset(self.thread_by_message)


class SlackReader:
    """Reads for one run; remembers the names and channels it has looked up."""

    def __init__(self, session: api.Session) -> None:
        self._session = session
        self.user_name = functools.cache(self._user_name)
        self.channel = functools.cache(self.channel_now)

    @property
    def user_id(self) -> str:
        return self._session.user_id

    def _user_name(self, user_id: str) -> str:
        try:
            user = api.call(self._session, "users.info", user=user_id)["user"]
        except api.SlackError:
            return user_id
        profile = user.get("profile", {})
        return str(profile.get("display_name") or profile.get("real_name") or user.get("name") or user_id)

    def channel_now(self, channel_id: str) -> Channel:
        """`channel`, asked of Slack afresh: a channel can turn private while we read."""
        found = api.call(self._session, "conversations.info", channel=channel_id)["channel"]
        return Channel(
            id=channel_id,
            name=found.get("name", channel_id),
            is_readable=_is_readable(found),
        )

    def _pages(self, method: api.ReadMethod, **params: str) -> ty.Iterator[dict[str, ty.Any]]:
        cursor = ""
        while True:
            page = {"cursor": cursor} if cursor else {}
            body = api.call(self._session, method, limit=_PAGE_SIZE, **params, **page)
            yield from body.get("messages") or []
            cursor = (body.get("response_metadata") or {}).get("next_cursor", "")
            if not cursor:
                return

    def search(self, day: dt.date) -> Found:
        """Threads in public channels with a message on `day`, whether or not the user is in the channel."""
        matches: list[dict[str, ty.Any]] = []
        for page in range(1, _SEARCH_MAX_PAGES + 1):
            found = api.call(
                self._session,
                "search.messages",
                query=f"on:{day.isoformat()} -is:dm",
                sort="timestamp",
                count=str(_SEARCH_PAGE_SIZE),
                page=str(page),
            )["messages"]
            matches += [match for match in found["matches"] if _is_public_match(match["channel"])]
            if page >= found["paging"]["pages"]:
                break
        return Found(
            {
                (m["channel"]["id"], m["ts"]): _ref_from_permalink(
                    m["channel"]["id"], m["ts"], m["permalink"]
                )
                for m in matches
            }
        )

    def channel_roots(self, channel_id: str, since: dt.datetime) -> set[ThreadRef]:
        """A reply that was also sent to the channel stands for its thread."""
        return {
            ThreadRef(channel_id, message.get("thread_ts", message["ts"]))
            for message in self._pages(
                "conversations.history", channel=channel_id, oldest=f"{since.timestamp():.6f}"
            )
            if message.get("subtype") not in _NOT_CONVERSATION
        }

    def thread(self, ref: ThreadRef) -> Thread | None:
        """None when nothing a person wrote is left in it."""
        if not self.channel(ref.channel_id).is_readable:
            raise ValueError(f"{ref.channel_id} is not a public channel the user is in")

        try:
            raw = list(self._pages("conversations.replies", channel=ref.channel_id, ts=ref.root_ts))
        except api.SlackError as error:
            if error.code in ("thread_not_found", "message_not_found"):
                return None
            raise

        messages = tuple(
            self._message(message)
            for message in sorted(raw, key=lambda m: m["ts"])
            if message.get("subtype") not in _NOT_CONVERSATION
        )
        if not any(message.user_id for message in messages):
            return None

        host = urllib.parse.urlparse(self._session.api_url).hostname
        return Thread(
            ref=ref,
            channel_name=self.channel(ref.channel_id).name,
            link=f"https://{host}/archives/{ref.channel_id}/p{ref.root_ts.replace('.', '')}",
            messages=messages,
        )

    def _message(self, raw: dict[str, ty.Any]) -> Message:
        is_bot = bool(raw.get("bot_id"))
        user_id = "" if is_bot else raw.get("user", "")
        bot_name = (raw.get("bot_profile") or {}).get("name") or raw.get("username") or "a bot"
        text = raw.get("text") or ""
        files = [f"[file: {file.get('name', 'unnamed')}]" for file in raw.get("files") or []]
        return Message(
            ts=raw["ts"],
            user_id=user_id,
            author=self.user_name(user_id) if user_id else f"{bot_name} (bot)",
            text="\n".join([_plain(text, self.user_name), *files]).strip(),
            mentioned_user_ids=frozenset(
                target for sigil, target, _ in _MENTION.findall(text) if sigil == "@"
            ),
        )


_PRIVATE_FLAGS: ty.Final = ("is_private", "is_im", "is_mpim", "is_group")


def _is_public_match(channel: dict[str, ty.Any]) -> bool:
    """A first cut on what search returns; `_is_readable` decides."""
    return not any(channel.get(flag) for flag in _PRIVATE_FLAGS)


def _is_readable(channel: dict[str, ty.Any]) -> bool:
    return (
        channel.get("is_channel") is True
        and channel.get("is_member") is True
        and channel.get("is_private") is False
        and not any(channel.get(flag) for flag in _PRIVATE_FLAGS)
    )


def _ref_from_permalink(channel_id: str, ts: str, permalink: str) -> ThreadRef:
    query = urllib.parse.parse_qs(urllib.parse.urlparse(permalink).query)
    return ThreadRef(channel_id, query.get("thread_ts", [ts])[0])


def _plain(text: str, user_name: ty.Callable[[str], str]) -> str:
    def mention(found: re.Match[str]) -> str:
        sigil, target, label = found.groups()
        if sigil == "@":
            return f"@{label or user_name(target)}"
        return f"{'#' if sigil == '#' else '@'}{label or target}"

    text = _LINK.sub(lambda m: f"{m[2]} ({m[1]})" if m[2] else m[1], text)
    return html.unescape(_MENTION.sub(mention, text))


def as_of(thread: Thread, moment: dt.datetime) -> Thread | None:
    """The thread as it stood at `moment`; None if it hadn't started."""
    posted = tuple(message for message in thread.messages if message.posted_at <= moment)
    return thread._replace(messages=posted) if posted else None
