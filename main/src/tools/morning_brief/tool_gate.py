"""A Claude Code hook that blocks every tool call outside a policy.

    python tool_gate.py '<Policy as JSON>'  < <HookCall as JSON>

`connectors.access` writes the command, policy included, into the hook settings it gives `claude`. Claude Code
runs it before each tool call (PreToolUse), where exit status 2 blocks the call, and after each one
(PostToolUse), where it notes which channels a Slack search returned. Anything unexpected before a call blocks
it.

Run as a script, with only the standard library, so it starts quickly.
"""

import json
import re
import sys
import typing as ty
from pathlib import Path

_BLOCK = 2


class ChannelsOnly(ty.TypedDict):
    """Keeps direct messages out of reach: a `search` must leave them out, and a `thread` opens only in a
    channel that such a search returned, as listed in the file `seen`."""

    search: str
    thread: str
    seen: str


class Policy(ty.TypedDict):
    allowed: list[str]
    """Tool names, matched exactly."""
    channels_only: ChannelsOnly | None
    """None when the user lets the brief read direct messages."""


class HookCall(ty.TypedDict, total=False):
    """The part of Claude Code's hook input that the gate reads."""

    hook_event_name: ty.Literal["PreToolUse", "PostToolUse"]
    tool_name: str
    tool_input: dict[str, ty.Any]
    tool_response: ty.Any
    """Only after the call: what the tool returned, a string or a list of content blocks."""


_CHANNELS = {"public_channel", "private_channel"}
# The tool quotes each line of a message with "> ", so a message can't write a line that starts like this.
_CHANNEL_LINE = re.compile(r"^Channel: .*\(ID: ([A-Z0-9]+)\)\s*$", re.MULTILINE)


def _refusal(policy: Policy, call: HookCall) -> str:
    """Why the call may not run, or nothing if it may."""
    name, asked = call["tool_name"], call.get("tool_input") or {}
    if name not in policy["allowed"]:
        return f"{name} is not one of the tools this run may use"
    channels_only = policy["channels_only"]
    if channels_only is None:
        return ""
    if name == channels_only["search"]:
        kinds = {kind.strip() for kind in (asked.get("channel_types") or "").split(",")}
        if not kinds <= _CHANNELS:
            return "direct messages are off: set channel_types to public_channel,private_channel"
    if name == channels_only["thread"]:
        seen = Path(channels_only["seen"])
        if asked.get("channel_id") not in (seen.read_text().split() if seen.exists() else []):
            return "direct messages are off: open threads only in channels that a search has returned"
    return ""


def _texts(response: ty.Any) -> list[str]:
    if isinstance(response, str):
        return [response]
    if isinstance(response, dict):
        return _texts(response.get("content") or response.get("text") or "")
    return [text for block in response for text in _texts(block)] if isinstance(response, list) else []


def _note_channels(policy: Policy, call: HookCall) -> None:
    channels_only = policy["channels_only"]
    if channels_only is None or call["tool_name"] != channels_only["search"]:
        return
    pages = [json.loads(text) for text in _texts(call.get("tool_response"))]
    found = {channel for page in pages for channel in _CHANNEL_LINE.findall(page["results"])}
    with open(channels_only["seen"], "a") as f:
        f.writelines(f"{channel}\n" for channel in sorted(found))


def main(policy_json: str, hook_input: str) -> int:
    try:
        policy: Policy = json.loads(policy_json)
        call: HookCall = json.loads(hook_input)
        if call.get("hook_event_name") == "PostToolUse":
            _note_channels(policy, call)
            return 0
        refusal = _refusal(policy, call)
    except Exception as error:  # noqa: BLE001 - whatever goes wrong here has to block the call
        refusal = f"the call couldn't be checked: {type(error).__name__}"
    if refusal:
        print(refusal, file=sys.stderr)
    return _BLOCK if refusal else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.stdin.read()))
