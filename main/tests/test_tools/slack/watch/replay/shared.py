import datetime as dt

from tools.slack.threads import Message, Thread, ThreadRef

ME = "ME"
MONDAY = dt.date(2026, 12, 7)


def at(clock: str, *, day: dt.date = MONDAY) -> dt.datetime:
    return dt.datetime.combine(day, dt.time.fromisoformat(clock)).astimezone()


def message(
    posted_at: dt.datetime, *, user_id: str = "ANA", mentions: frozenset[str] = frozenset()
) -> Message:
    return Message(f"{posted_at.timestamp():.6f}", user_id, user_id, "text", mentions)


def thread(*messages: Message) -> Thread:
    return Thread(ThreadRef("C1", messages[0].ts), "data", "link", messages)
