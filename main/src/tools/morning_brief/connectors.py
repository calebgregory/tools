"""The Slack and Outlook tools Claude may use for a brief, and the flags that hold it to them."""

import json
import shlex
import sys
import typing as ty
from pathlib import Path

_SLACK: ty.Final = "mcp__claude_ai_Slack__"
_OUTLOOK: ty.Final = "mcp__claude_ai_Microsoft_365__"
SLACK_SEARCH: ty.Final = f"{_SLACK}slack_search_public_and_private"
SLACK_THREAD: ty.Final = f"{_SLACK}slack_read_thread"
EMAIL_SEARCH: ty.Final = f"{_OUTLOOK}outlook_email_search"
CALENDAR_SEARCH: ty.Final = f"{_OUTLOOK}outlook_calendar_search"
OUTLOOK_READ: ty.Final = f"{_OUTLOOK}read_resource"
READ_TOOLS: ty.Final = (SLACK_SEARCH, SLACK_THREAD, EMAIL_SEARCH, CALENDAR_SEARCH, OUTLOOK_READ)

_HARNESS_TOOLS: ty.Final = ("ToolSearch", "StructuredOutput")
"""Claude Code's own: one loads a connector's tools, the other returns the answer. Neither reaches outside."""
_GATE: ty.Final = Path(__file__).with_name("tool_gate.py")
_BUILT_IN_TOOLS: ty.Final = (
    *("Task", "Agent", "Bash", "CronCreate", "CronDelete", "CronList", "Edit", "EnterWorktree"),
    *("ExitWorktree", "Glob", "Grep", "ListAgents", "Monitor", "NotebookEdit"),
    *("PublishPlugin", "PushNotification", "Read", "RemoteTrigger", "ReportFindings", "ScheduleWakeup"),
    *("SendMessage", "ShareOnboardingGuide", "Skill", "TaskStop", "WebFetch", "WebSearch", "Workflow"),
    "Write",
)


def access(read_tools: ty.Sequence[str] = READ_TOOLS) -> tuple[str, ...]:
    """Flags for `claude` that let it call `read_tools` and nothing else.

    The gate decides: Claude Code asks it before every call, whatever the tool and wherever it came from.
    `dontAsk` refuses what isn't allowed as well, so a gate that fails to start leaves nothing open. Hiding
    the built-in tools only saves Claude from trying them.

    We can't name the tools to keep with `--tools`. Claude Code starts before the connectors attach, and
    drops ToolSearch, the only way to reach them, if no tool is left for it to load. McpTaskCheck stays
    visible for the same reason; the gate blocks it.
    """
    allowed = (*_HARNESS_TOOLS, *read_tools)
    command = shlex.join([sys.executable, "-I", str(_GATE), *allowed])
    hooks = {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": command}]}]}
    return (
        *("--setting-sources", "", "--settings", json.dumps({"hooks": hooks})),
        *("--permission-mode", "dontAsk", "--allowedTools", ",".join(allowed)),
        *("--disallowedTools", ",".join(_BUILT_IN_TOOLS)),
    )
