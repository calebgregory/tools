"""Install and remove the launchd agents that run this package's commands in the background."""

import os
import plistlib
import shutil
import subprocess
import typing as ty
from pathlib import Path

import argh

_AGENTS_DIR: ty.Final = Path.home() / "Library/LaunchAgents"
_LOGS_DIR: ty.Final = Path.home() / "Library/Logs"

TOOLS_PATH: ty.Final = os.pathsep.join(
    [
        str(Path.home() / ".local/bin"),
        str(Path.home() / ".local/share/mise/shims"),  # keeps working when mise upgrades a tool
        *("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"),
    ]
)
"""A PATH on which an agent finds the user's own tools. launchd's has only the system's folders."""


class Agent(ty.NamedTuple):
    command: str
    """The installed command to run, which also names the agent and its log."""
    arguments: tuple[str, ...]
    starts: dict[str, ty.Any]
    """The launchd.plist keys that say when it runs, such as `StartInterval` or `WatchPaths`."""
    path: str = ""
    """PATH for the command; launchd's own when empty."""
    name: str = ""
    """Names the agent and its log, for a second agent of one command; the command's name when empty."""

    @property
    def label(self) -> str:
        return f"local.{self.name or self.command}"

    @property
    def plist_path(self) -> Path:
        return _AGENTS_DIR / f"{self.label}.plist"

    @property
    def log_path(self) -> Path:
        return _LOGS_DIR / f"{self.name or self.command}.log"


def render_plist(agent: Agent, executable: Path) -> bytes:
    return plistlib.dumps(
        {
            "Label": agent.label,
            "ProgramArguments": [str(executable), *agent.arguments],
            **agent.starts,
            **({"EnvironmentVariables": {"PATH": agent.path}} if agent.path else {}),
            "StandardOutPath": str(agent.log_path),
            "StandardErrorPath": str(agent.log_path),
        }
    )


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _stop(agent: Agent) -> None:
    # bootout fails when the agent isn't loaded, which is fine.
    subprocess.run(["launchctl", "bootout", f"{_domain()}/{agent.label}"], capture_output=True, check=False)


def install(agent: Agent) -> None:
    """Replaces the agent if it is already running."""
    executable = shutil.which(agent.command)
    if executable is None:
        raise argh.CommandError(
            f"{agent.command} isn't on PATH; install ~/tools/main with `uv tool install`"
        )

    agent.plist_path.parent.mkdir(parents=True, exist_ok=True)
    agent.plist_path.write_bytes(render_plist(agent, Path(executable)))
    _stop(agent)
    subprocess.run(["launchctl", "bootstrap", _domain(), str(agent.plist_path)], check=True)


def uninstall(agent: Agent) -> bool:
    """Whether there was one to remove."""
    was_installed = agent.plist_path.exists()
    _stop(agent)
    agent.plist_path.unlink(missing_ok=True)
    return was_installed
