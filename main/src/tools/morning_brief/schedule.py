"""When a brief is made without being asked for, and how the user hears of it."""

import datetime as dt
import logging
import socket
import subprocess
import typing as ty
from pathlib import Path

from tools import launchd

logger = logging.getLogger(__name__)

AGENT: ty.Final = launchd.Agent(
    "morning-brief",
    ("run-if-due",),
    # Every quarter hour, so that the time and the days stay settings. A calendar schedule, unlike an
    # interval, also starts the agent when the Mac wakes after sleeping through one.
    starts={"StartCalendarInterval": [{"Minute": minute} for minute in (0, 15, 30, 45)]},
    path=launchd.TOOLS_PATH,
)

LATEST: ty.Final = dt.time(23, 45)
"""The agent's last start of a day. A brief due after it would never be made."""

_CLAUDE_API: ty.Final = ("api.anthropic.com", 443)
_NOTIFY: ty.Final = (
    "on run argv\ndisplay notification (item 1 of argv) with title (item 2 of argv)\nend run"
)


def may_act(now: dt.datetime, *, at: dt.time, workdays: frozenset[int]) -> bool:
    """Whether the user's settings let the agent do anything now, be it reading, drawing or notifying."""
    return now.weekday() in workdays and now >= dt.datetime.combine(now.date(), at, now.tzinfo)


def needs_reading(
    now: dt.datetime, *, at: dt.time, last_tried: dt.date | None, last_made: dt.datetime | None
) -> bool:
    """Whether to read everything for today's brief: once a day, unless the user had it read since `at`."""
    is_made = last_made is not None and last_made >= dt.datetime.combine(now.date(), at, now.tzinfo)
    return last_tried != now.date() and not is_made


def read_last_tried(path: Path) -> dt.date | None:
    try:
        return dt.date.fromisoformat(path.read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def is_online() -> bool:
    """Just after the Mac wakes, the agent can run before the network is back."""
    try:
        socket.create_connection(_CLAUDE_API, timeout=5).close()
    except OSError:
        return False
    return True


def notify(message: str) -> None:
    """Text goes in as an argument, so nothing in it runs as AppleScript."""
    done = subprocess.run(
        ["osascript", "-e", _NOTIFY, message, "Morning brief"], capture_output=True, text=True, check=False
    )
    if done.returncode:
        logger.warning("the notification failed: %s", done.stderr.strip())
