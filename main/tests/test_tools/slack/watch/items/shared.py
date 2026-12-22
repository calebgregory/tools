import datetime as dt

from tools.slack.threads import Message, Thread, ThreadRef
from tools.slack.watch.items import Item
from tools.slack.watch.judge import Kind, Verdict

ME = "ME"
NOON = dt.datetime(2026, 12, 7, 12, tzinfo=dt.UTC)


def ts(at: dt.datetime) -> str:
    return f"{at.timestamp():.6f}"


def message(at: dt.datetime, *, user_id: str = "ANA", mentions: frozenset[str] = frozenset()) -> Message:
    return Message(ts(at), user_id, user_id.title(), "text", mentions)


def thread(*messages: Message) -> Thread:
    return Thread(
        ThreadRef("C1", messages[0].ts), "data", f"https://x.slack.com/{messages[0].ts}", messages
    )


def verdict(kind: Kind, *, raised_by: Message | None = None, score: int = 70) -> Verdict:
    return Verdict(kind, "Boats", score, "why", raised_by.ts if raised_by and kind == "speak_into" else "")


def item(
    *,
    kind: str = "speak_into",
    at: dt.datetime = NOON,
    link: str = "https://x.slack.com/1",
    **overrides: object,
) -> Item:
    fields: dict[str, object] = dict(
        ref=ThreadRef("C1", "1"), link=link, channel_name="data", kind=kind, topic="Boats", score=70, why="why",
        author="Ana", raised_at=at, opened_ts="", found_at=at, updated_at=at,
    )  # fmt: skip
    return Item(**(fields | overrides))  # type: ignore[arg-type]
