import plistlib
from pathlib import Path

from tools import launchd


def test_a_plist_says_what_runs_and_when() -> None:
    agent = launchd.Agent("my-tool", ("sync",), {"StartInterval": 900}, path="/a:/b")

    plist = plistlib.loads(launchd.render_plist(agent, Path("/bin/my-tool")))

    log = str(Path.home() / "Library/Logs/my-tool.log")
    assert plist == {
        "Label": "local.my-tool",
        "ProgramArguments": ["/bin/my-tool", "sync"],
        "StartInterval": 900,
        "EnvironmentVariables": {"PATH": "/a:/b"},
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }


def test_an_agent_without_a_path_keeps_launchds_own() -> None:
    agent = launchd.Agent("my-tool", (), {"RunAtLoad": True})

    assert "EnvironmentVariables" not in plistlib.loads(launchd.render_plist(agent, Path("/bin/my-tool")))
