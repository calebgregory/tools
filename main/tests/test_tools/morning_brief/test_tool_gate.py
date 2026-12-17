"""Runs the gate as Claude Code does. Exit status 2 is the only one that blocks a call."""

import json
import shlex
import subprocess

import pytest
from tools.morning_brief import connectors


def _gate_command() -> list[str]:
    flags = connectors.access()
    settings = json.loads(flags[flags.index("--settings") + 1])
    [hook] = settings["hooks"]["PreToolUse"]
    assert hook["matcher"] == "*"
    return shlex.split(hook["hooks"][0]["command"])


@pytest.mark.parametrize(
    ("hook_input", "status"),
    [
        *[(json.dumps({"tool_name": name}), 0) for name in (*connectors.READ_TOOLS, "ToolSearch")],
        (json.dumps({"tool_name": "mcp__claude_ai_Slack__slack_send_message"}), 2),
        (json.dumps({"tool_name": f"{connectors.SLACK_SEARCH}_and_delete"}), 2),
        (json.dumps({"tool_name": "Bash"}), 2),
        (json.dumps({"tool_name": None}), 2),
        (json.dumps({}), 2),
        (json.dumps([]), 2),
        ("not json", 2),
        ("", 2),
    ],
)
def test_blocks_everything_but_the_named_tools(hook_input: str, status: int) -> None:
    done = subprocess.run(_gate_command(), input=hook_input, capture_output=True, text=True, check=False)

    assert done.returncode == status


def test_a_gate_that_is_missing_blocks_too() -> None:
    command = [arg.replace("tool_gate.py", "gone.py") for arg in _gate_command()]

    done = subprocess.run(command, input="{}", capture_output=True, text=True, check=False)

    assert done.returncode == 2


def test_what_the_gate_does_not_allow_is_not_allowed_by_the_flags_either() -> None:
    flags = connectors.access(["mcp__x__read"])

    assert flags[flags.index("--permission-mode") + 1] == "dontAsk"
    assert flags[flags.index("--allowedTools") + 1] == "ToolSearch,StructuredOutput,mcp__x__read"
