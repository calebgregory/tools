"""One-way copies of local files into the work vault, for coworkers to read through Relay.

`sync-vault` merges two editable sides interactively. This overwrites the shared copy without asking,
so the copy is read-only in effect: a coworker's edit lasts until the source next changes. A launchd
agent runs `share-to-relay sync` whenever a source or `.env.toml` changes.

The shares are listed in `.env.toml` under `[[vault.work.shares]]`.
"""

import logging
import os
import plistlib
import shutil
import subprocess
import typing as ty
from pathlib import Path

import argh

from tools import env

logger = logging.getLogger(__name__)

_DEFAULT_HEADER: ty.Final = (
    "> [!info] A script copies this file from its owner's own notes and overwrites any edit made here."
)
_AGENT_LABEL: ty.Final = "local.share-to-relay"
_AGENT_PLIST_PATH: ty.Final = Path.home() / "Library/LaunchAgents" / f"{_AGENT_LABEL}.plist"
_AGENT_LOG_PATH: ty.Final = Path.home() / "Library/Logs/share-to-relay.log"

ShareState = ty.Literal["up_to_date", "differs", "not_copied", "source_missing"]
SyncOutcome = ty.Literal["copied", "unchanged", "source_missing"]


class _ResolvedShare(ty.NamedTuple):
    source: Path
    dest: Path
    """Absolute."""


def _shared_content(header: str, source_text: str) -> str:
    return f"{header}\n\n{source_text}"


def _share_state(share: _ResolvedShare, header: str) -> ShareState:
    if not share.source.is_file():
        return "source_missing"
    if not share.dest.is_file():
        return "not_copied"
    if share.dest.read_text() == _shared_content(header, share.source.read_text()):
        return "up_to_date"
    return "differs"


def _sync_share(share: _ResolvedShare, header: str) -> SyncOutcome:
    state = _share_state(share, header)
    if state == "source_missing":
        logger.warning("source missing, nothing copied: %s", share.source)
        return "source_missing"
    # launchd also fires on saves that change nothing; skip those so Relay doesn't sync a no-op.
    if state == "up_to_date":
        return "unchanged"

    share.dest.parent.mkdir(parents=True, exist_ok=True)
    # Write in place rather than rename over the file, so Relay sees an edit to the same document.
    with share.dest.open("w") as f:
        f.write(_shared_content(header, share.source.read_text()))
    logger.info("copied %s -> %s", share.source, share.dest)
    return "copied"


def _render_agent_plist(executable: Path, watch_paths: list[Path]) -> bytes:
    return plistlib.dumps(
        {
            "Label": _AGENT_LABEL,
            "ProgramArguments": [str(executable), "sync"],
            "WatchPaths": [str(path) for path in watch_paths],
            "RunAtLoad": True,
            "StandardErrorPath": str(_AGENT_LOG_PATH),
        }
    )


def _install_agent(watch_paths: list[Path]) -> None:
    """Replaces any running agent, which picks up a changed list of sources."""
    executable = shutil.which("share-to-relay")
    if executable is None:
        raise argh.CommandError("share-to-relay isn't on PATH; install ~/tools/main with `uv tool install`")

    _AGENT_PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    _AGENT_PLIST_PATH.write_bytes(_render_agent_plist(Path(executable), watch_paths))
    domain = f"gui/{os.getuid()}"
    # bootout fails when the agent isn't loaded yet, which is fine.
    subprocess.run(["launchctl", "bootout", f"{domain}/{_AGENT_LABEL}"], capture_output=True)
    subprocess.run(["launchctl", "bootstrap", domain, str(_AGENT_PLIST_PATH)], check=True)


class _Shares(ty.NamedTuple):
    work_vault_root: Path
    header: str
    shares: list[_ResolvedShare]


def _load_shares() -> _Shares:
    work = env.require_env().vault.work
    if work.root is None:
        raise argh.CommandError(f"set [vault.work] root in {env.env_toml_path()}")
    return _Shares(
        work_vault_root=work.root,
        header=work.share_header or _DEFAULT_HEADER,
        shares=[_ResolvedShare(source=s.source, dest=work.root / s.dest) for s in work.shares],
    )


def _dest_in_work_vault(dest: str, work_vault_root: Path) -> Path:
    """Takes a dest relative to the vault root, or a path inside it, and returns it relative to the root."""
    dest_path = Path(dest).expanduser()
    absolute = (dest_path if dest_path.is_absolute() else work_vault_root / dest_path).resolve()
    if not absolute.is_relative_to(work_vault_root.resolve()):
        raise argh.CommandError(f"{dest} is outside the work vault, {work_vault_root}")
    return absolute.relative_to(work_vault_root.resolve())


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


@argh.named("sync")
def sync_all() -> None:
    """Copy every share whose source changed. The launchd agent runs this; you rarely need to."""
    loaded = _load_shares()
    for share in loaded.shares:
        _sync_share(share, loaded.header)


def install() -> None:
    """(Re)install the launchd agent so it watches every source in .env.toml. Run after editing it."""
    loaded = _load_shares()
    _install_agent([env.env_toml_path(), *(share.source for share in loaded.shares)])
    print(f"watching {len(loaded.shares)} source(s); log at {_AGENT_LOG_PATH}")


def add(source: str, dest: str) -> None:
    """Share SOURCE as DEST, a path relative to the work vault's root (or inside it)."""
    loaded = _load_shares()
    source_path = Path(source).expanduser().resolve()
    if not source_path.is_file():
        raise argh.CommandError(f"no such file: {source_path}")
    dest_rel = _dest_in_work_vault(dest, loaded.work_vault_root)
    if any(share.dest == loaded.work_vault_root / dest_rel for share in loaded.shares):
        raise argh.CommandError(f"something is already shared as {dest_rel}")

    env.add_work_vault_share(env.WorkVaultShare(source=source_path, dest=dest_rel))
    # The agent's first run copies the new share.
    install()


def remove(dest: str, delete_copy: bool = False) -> None:
    """Stop sharing the file copied to DEST. Its copy stays in Relay unless --delete-copy."""
    loaded = _load_shares()
    dest_rel = _dest_in_work_vault(dest, loaded.work_vault_root)
    removed = env.remove_work_vault_share(dest_rel)
    if removed is None:
        raise argh.CommandError(f"nothing is shared as {dest_rel}; see `share-to-relay list`")

    copy_path = loaded.work_vault_root / dest_rel
    if delete_copy and copy_path.is_file():
        logger.warning("deleting the shared copy, for coworkers too: %s", copy_path)
        copy_path.unlink()
    install()


_STATE_DESCRIPTIONS: ty.Final[dict[ShareState, str]] = {
    "up_to_date": "up to date",
    "differs": "differs from source: a coworker's edit, or a sync that hasn't run",
    "not_copied": "not copied yet",
    "source_missing": "source missing",
}


@argh.named("list")
def list_shares() -> None:
    """Show each share and whether its copy matches its source."""
    loaded = _load_shares()
    home = str(Path.home())
    for share in loaded.shares:
        state = _share_state(share, loaded.header)
        source = str(share.source).replace(home, "~", 1)
        dest = share.dest.relative_to(loaded.work_vault_root)
        print(f"{source}  ->  {dest}    {_STATE_DESCRIPTIONS[state]}")


def cli() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%F %T")
    argh.dispatch_commands([sync_all, install, add, remove, list_shares])
