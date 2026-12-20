"""The Slack and Outlook tools Claude may use for a brief, and the flags that hold it to them."""

import json
import re
import shlex
import subprocess
import sys
import typing as ty
from pathlib import Path

from tools.morning_brief import tool_gate

_SLACK: ty.Final = "mcp__claude_ai_Slack__"
_OUTLOOK: ty.Final = "mcp__claude_ai_Microsoft_365__"
SLACK_SEARCH: ty.Final = f"{_SLACK}slack_search_public_and_private"
SLACK_THREAD: ty.Final = f"{_SLACK}slack_read_thread"
EMAIL_SEARCH: ty.Final = f"{_OUTLOOK}outlook_email_search"
CALENDAR_SEARCH: ty.Final = f"{_OUTLOOK}outlook_calendar_search"
OUTLOOK_READ: ty.Final = f"{_OUTLOOK}read_resource"
_SLACK_TOOLS: ty.Final = (SLACK_SEARCH, SLACK_THREAD)
_OUTLOOK_TOOLS: ty.Final = (EMAIL_SEARCH, CALENDAR_SEARCH, OUTLOOK_READ)

CHANNELS_ONLY: ty.Final = "public_channel,private_channel"
"""The kinds of Slack conversation to search when direct messages are off limits."""


_HOOK_FAILURES_BLOCK_SINCE: ty.Final = (2, 1, 295)
"""The first Claude Code that knows `onFailure`. An older one ignores it, and the gate with it would be open."""
_GATE_TIMEOUT_SECONDS: ty.Final = 30


class Reach(ty.NamedTuple):
    """What the user lets a brief read."""

    slack: bool
    slack_dms: bool
    outlook: bool

    @property
    def tools(self) -> tuple[str, ...]:
        return (*(_SLACK_TOOLS if self.slack else ()), *(_OUTLOOK_TOOLS if self.outlook else ()))


_HARNESS_TOOLS: ty.Final = ("ToolSearch", "StructuredOutput")
"""Claude Code's own: one loads a connector's tools, the other returns the answer. Neither reaches outside."""
_GATE: ty.Final = Path(tool_gate.__file__)
_BUILT_IN_TOOLS: ty.Final = (
    *("Task", "Agent", "Bash", "CronCreate", "CronDelete", "CronList", "Edit", "EnterWorktree"),
    *("ExitWorktree", "Glob", "Grep", "ListAgents", "Monitor", "NotebookEdit"),
    *("PublishPlugin", "PushNotification", "Read", "RemoteTrigger", "ReportFindings", "ScheduleWakeup"),
    *("SendMessage", "ShareOnboardingGuide", "Skill", "TaskStop", "WebFetch", "WebSearch", "Workflow"),
    "Write",
)


def check_claude_version() -> None:
    """Refuses a Claude Code that couldn't be held to `access`."""
    printed = subprocess.run(["claude", "--version"], capture_output=True, text=True, check=True).stdout
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", printed)
    if found is None or tuple(map(int, found.groups())) < _HOOK_FAILURES_BLOCK_SINCE:
        needed = ".".join(map(str, _HOOK_FAILURES_BLOCK_SINCE))
        raise RuntimeError(f"reading messages needs Claude Code {needed} or later, not {printed.strip()!r}")


def access(reach: Reach, seen_channels: Path) -> tuple[str, ...]:
    """Flags for `claude` that let it call the tools within `reach` and nothing else.

    `seen_channels` is a file of this brief's own. With direct messages off, the gate makes every Slack search
    leave them out and notes there which channels the searches found. Claude may open threads only in those,
    since a group message's id can look like a channel's.

    The gate decides: Claude Code asks it before every call, whatever the tool and wherever it came from. If
    the gate crashes or stalls, `onFailure` blocks the call; without it Claude Code would let the call through,
    and `dontAsk`, which knows only the tools' names, would allow a search of direct messages. Hiding the
    built-in tools only saves Claude from trying them.

    We can't name the tools to keep with `--tools`. Claude Code starts before the connectors attach, and
    drops ToolSearch, the only way to reach them, if no tool is left for it to load. McpTaskCheck stays
    visible for the same reason; the gate blocks it.
    """
    allowed = (*_HARNESS_TOOLS, *reach.tools)
    policy = tool_gate.Policy(
        allowed=list(allowed),
        channels_only=None
        if reach.slack_dms
        else tool_gate.ChannelsOnly(search=SLACK_SEARCH, thread=SLACK_THREAD, seen=str(seen_channels)),
    )
    command = {
        "type": "command",
        "command": shlex.join([sys.executable, "-I", str(_GATE), json.dumps(policy)]),
        "timeout": _GATE_TIMEOUT_SECONDS,
    }
    hooks = {
        "PreToolUse": [{"matcher": "*", "hooks": [{**command, "onFailure": "block"}]}],
        "PostToolUse": [{"matcher": "*", "hooks": [command]}],
    }
    return (
        *("--setting-sources", "", "--settings", json.dumps({"hooks": hooks})),
        *("--permission-mode", "dontAsk", "--allowedTools", ",".join(allowed)),
        *("--disallowedTools", ",".join(_BUILT_IN_TOOLS)),
    )
