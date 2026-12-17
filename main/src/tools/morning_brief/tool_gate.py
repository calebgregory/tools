"""A Claude Code PreToolUse hook that blocks every tool not named on its command line.

Run as a script, with only the standard library, so it starts quickly. Exit status 2 is the only one that
makes Claude Code block the call, so anything unexpected ends in it too.
"""

import json
import sys

_BLOCK = 2


def main(allowed: list[str], hook_input: str) -> int:
    try:
        tool_name = json.loads(hook_input)["tool_name"]
    except Exception:  # noqa: BLE001 - whatever goes wrong here has to block the call
        tool_name = None
    if tool_name in allowed:
        return 0
    print(f"{tool_name} is not one of the tools this run may use", file=sys.stderr)
    return _BLOCK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin.read()))
