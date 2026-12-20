"""Calls and results in the shapes the Slack and Outlook tools use."""

import json
import typing as ty

from tools.claude import ToolCall
from tools.morning_brief import connectors

LAST_PAGE: ty.Final = "End of results - No more pages available.\n"


def slack_record(
    channel: str, ts: str, *, root: str = "", n_replies: int = 0, author: str = "U2", text: str = "hi"
) -> str:
    thread = f"?thread_ts={root}&cid={channel}" if root else ""
    link = f"https://acme.slack.com/archives/{channel}/p{ts.replace('.', '')}{thread}"
    quoted = "\n".join(f"> {line}" for line in text.split("\n"))
    reply_count = f"Reply count: {n_replies}\n" if n_replies else ""
    return (
        f"Channel: #data (ID: {channel})\nFrom: Ana <ana@example.com> (ID: {author}) \n"
        f"Time: 2026-01-02 03:04:05 EST\nMessage_ts: {ts}\n{reply_count}Permalink: [link]({link})\n"
        f"Text: \n{quoted}\n\n---\n\n"
    )


def slack_page(*records: str, info: str = LAST_PAGE, failed: bool = False, **asked: ty.Any) -> ToolCall:
    numbered = "".join(f"### Result {n} of {len(records)}\n{r}" for n, r in enumerate(records, 1))
    results = f"# Search Results for: \n\n{numbered or 'No results found.'}"
    text = json.dumps({"results": results, "pagination_info": info})
    return ToolCall(connectors.SLACK_SEARCH, asked, (text,), failed)


def more(cursor: str) -> str:
    return f"For the next page of results use cursor `{cursor}`\n"


def slack_reply(ts: str, *, author: str = "U2", text: str = "hi") -> str:
    quoted = "\n".join(f"> {line}" for line in text.split("\n"))
    return f"--- Reply ---\nFrom: ana <ana@example.com> ({author})\nTime: x\nMessage TS: {ts}\n{quoted}\n\n"


def slack_thread(
    channel: str, ts: str, *replies: str, info: str = "", failed: bool = False, **asked: ty.Any
) -> ToolCall:
    text = json.dumps(
        {
            "messages": "".join(replies),
            "pagination_info": info or "There are no more messages in this thread.\n",
        }
    )
    return ToolCall(
        connectors.SLACK_THREAD, {"channel_id": channel, "message_ts": ts, **asked}, (text,), failed
    )


def email(uri: str, *, sender: str = "ana@example.com", subject: str = "Hello", link: str = "") -> str:
    web_link = link or f"https://outlook.office365.com/owa/?ItemID={uri[-1]}"
    return json.dumps({"uri": uri, "sender": sender, "subject": subject, "webLink": web_link})


def outlook_page(
    tool: str, *results: str, then: int = 0, total: int | None = None, failed: bool = False, **asked: ty.Any
) -> ToolCall:
    """A page of an Outlook search; `then` is the offset of the next one."""
    next_page = {"moreResults": True, "nextOffset": then} if then else {}
    return ToolCall(
        tool,
        asked,
        (*results, json.dumps({"totalResultCount": len(results) if total is None else total, **next_page})),
        failed,
    )


def opened(uri: str, *, failed: bool = False) -> ToolCall:
    return ToolCall(connectors.OUTLOOK_READ, {"uri": uri}, ("{}",), failed)
