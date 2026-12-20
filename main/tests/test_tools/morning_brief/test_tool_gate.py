"""Runs the gate as Claude Code does. Exit status 2 is the only one that blocks a call."""

import contextlib
import json
import shlex
import subprocess
import typing as ty
from pathlib import Path

import pytest
from tools.morning_brief import connectors
from tools.morning_brief.connectors import SLACK_SEARCH, SLACK_THREAD, Reach

from .connector_results import slack_page, slack_record

_EVERYTHING = Reach(slack=True, slack_dms=True, outlook=True)
_CHANNELS = _EVERYTHING._replace(slack_dms=False)


def _command(reach: Reach, seen_channels: Path, event: str = "PreToolUse") -> list[str]:
    flags = connectors.access(reach, seen_channels)
    [hook] = json.loads(flags[flags.index("--settings") + 1])["hooks"][event]
    assert hook["matcher"] == "*"
    return shlex.split(hook["hooks"][0]["command"])


def _status(command: list[str], hook_input: str) -> int:
    return subprocess.run(command, input=hook_input, capture_output=True, text=True, check=False).returncode


def _call(tool_name: ty.Any, **tool_input: ty.Any) -> str:
    return json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool_name, "tool_input": tool_input})


@pytest.mark.parametrize(
    ("hook_input", "status"),
    [
        *[(_call(name), 0) for name in (*_EVERYTHING.tools, "ToolSearch")],
        (_call("mcp__claude_ai_Slack__slack_send_message"), 2),
        (_call(f"{SLACK_SEARCH}_and_delete"), 2),
        (_call("Bash"), 2),
        (_call(None), 2),
        (json.dumps({}), 2),
        (json.dumps([]), 2),
        ("not json", 2),
        ("", 2),
    ],
)
def test_blocks_everything_but_the_named_tools(hook_input: str, status: int, tmp_path: Path) -> None:
    assert _status(_command(_EVERYTHING, tmp_path / "seen"), hook_input) == status


@pytest.mark.parametrize(
    ("reach", "blocked"),
    [
        (_EVERYTHING._replace(slack=False), SLACK_SEARCH),
        (_EVERYTHING._replace(outlook=False), connectors.EMAIL_SEARCH),
        (_EVERYTHING._replace(outlook=False), connectors.CALENDAR_SEARCH),
    ],
)
def test_a_source_left_out_of_the_settings_cannot_be_read(
    reach: Reach, blocked: str, tmp_path: Path
) -> None:
    assert _status(_command(reach, tmp_path / "seen"), _call(blocked)) == 2


@pytest.mark.parametrize(
    ("asked", "status"),
    [
        ({"channel_types": "public_channel,private_channel"}, 0),
        ({"channel_types": "public_channel"}, 0),
        ({"channel_types": "public_channel, private_channel"}, 0),
        ({"channel_types": "im,mpim"}, 2),
        ({"channel_types": "public_channel,mpim"}, 2),
        ({"channel_types": ""}, 2),
        ({"channel_types": ["public_channel"]}, 2),
        ({}, 2),
    ],
)
def test_with_direct_messages_off_a_search_has_to_leave_them_out(
    asked: dict[str, ty.Any], status: int, tmp_path: Path
) -> None:
    assert _status(_command(_CHANNELS, tmp_path / "seen"), _call(SLACK_SEARCH, **asked)) == status


def test_with_direct_messages_off_only_threads_in_channels_a_search_found_open(tmp_path: Path) -> None:
    seen = tmp_path / "seen"
    imitation = "Channel: DM (ID: C2)"  # a message can name a conversation the user keeps private
    page = slack_page(slack_record("C1", "1700000000.000200", text=imitation))
    answered = {
        "hook_event_name": "PostToolUse",
        "tool_name": SLACK_SEARCH,
        "tool_response": [{"type": "text", "text": page.texts[0]}],
    }

    before = _status(_command(_CHANNELS, seen), _call(SLACK_THREAD, channel_id="C1"))
    _status(_command(_CHANNELS, seen, "PostToolUse"), json.dumps(answered))
    after = {
        channel: _status(_command(_CHANNELS, seen), _call(SLACK_THREAD, channel_id=channel))
        for channel in ("C1", "C2", "D1", None)
    }

    assert before == 2
    assert after == {"C1": 0, "C2": 2, "D1": 2, None: 2}


def test_with_direct_messages_on_any_thread_opens(tmp_path: Path) -> None:
    assert _status(_command(_EVERYTHING, tmp_path / "seen"), _call(SLACK_THREAD, channel_id="D1")) == 0


def test_a_gate_that_is_missing_blocks_too(tmp_path: Path) -> None:
    command = [arg.replace("tool_gate.py", "gone.py") for arg in _command(_EVERYTHING, tmp_path / "seen")]

    assert _status(command, _call("ToolSearch")) == 2


def test_what_the_gate_does_not_allow_is_not_allowed_by_the_flags_either(tmp_path: Path) -> None:
    flags = connectors.access(_EVERYTHING._replace(outlook=False), tmp_path / "seen")

    assert flags[flags.index("--permission-mode") + 1] == "dontAsk"
    assert flags[flags.index("--allowedTools") + 1].split(",") == [
        "ToolSearch",
        "StructuredOutput",
        SLACK_SEARCH,
        SLACK_THREAD,
    ]


def test_a_gate_that_crashes_or_stalls_blocks_the_call(tmp_path: Path) -> None:
    """Claude Code would otherwise go on, and the tools' names alone would let a search of everything through."""
    flags = connectors.access(_CHANNELS, tmp_path / "seen")
    [hook] = json.loads(flags[flags.index("--settings") + 1])["hooks"]["PreToolUse"]

    assert [command["onFailure"] for command in hook["hooks"]] == ["block"]


@pytest.mark.parametrize(
    ("printed", "is_refused"),
    [
        ("2.1.295 (Claude Code)", False),
        ("2.2.0 (Claude Code)", False),
        ("2.1.294 (Claude Code)", True),
        ("2.0.999 (Claude Code)", True),
        ("unknown", True),
    ],
)
def test_a_claude_code_that_ignores_failed_hooks_is_refused(
    printed: str, is_refused: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = subprocess.CompletedProcess([], 0, stdout=printed)
    monkeypatch.setattr(subprocess, "run", lambda *_, **__: answer)

    with pytest.raises(RuntimeError, match="2.1.295") if is_refused else contextlib.nullcontext():
        connectors.check_claude_version()
