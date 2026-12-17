import shutil
import tomllib
import typing as ty
from dataclasses import dataclass, field
from pathlib import Path

import tomlkit

# `.env.toml` does not exist until `require_env` copies the template, so the committed
# template and `.git` have to stand in for it when we look for the root.
_ROOT_MARKERS = (".env.toml", ".env.template.toml", ".git")


def _repo_root(start: Path) -> Path:
    """Nearest directory at or above `start` holding one of `_ROOT_MARKERS`.

    A filesystem walk rather than `git rev-parse`, so importing this module costs no
    subprocess; it is cheap enough for a shell prompt or a status line to pay per call.
    """
    for directory in (start, *start.parents):
        if any((directory / marker).exists() for marker in _ROOT_MARKERS):
            return directory
    raise EnvironmentError(f"found none of {_ROOT_MARKERS} at or above {start}")


_THIS_REPO_ROOT = _repo_root(Path(__file__).parent)
_ENV_TOML = _THIS_REPO_ROOT / ".env.toml"
_ENV_TEMPLATE = _THIS_REPO_ROOT / ".env.template.toml"


@dataclass
class LemonsConfig:
    project_targets: dict[str, Path] = field(default_factory=dict)
    auto_memory_paths: dict[str, Path] = field(default_factory=dict)
    """Per-project override of the path used to derive the auto-memory key
    (`~/.claude/projects/<key>/memory/`). Defaults to the project target if
    unset. Required when Claude Code's auto-memory key was derived from an
    ancestor of the project target (e.g. when target=~/work/notes/personal-work
    but the auto-memory dir is keyed off ~/work/notes)."""


@dataclass
class ImmichConfig:
    server_url: str = ""
    api_key: str = ""


@dataclass
class MainVaultConfig:
    root: Path | None = None
    walked_file: Path | None = None


@dataclass
class WorkVaultCurrentProjectConfig:
    personal: Path | None = None  # src
    shared: Path | None = None  # target


@dataclass
class WorkVaultShare:
    """A file that `share-to-relay` keeps a one-way copy of in the work vault."""

    source: Path
    dest: Path
    """Relative to the work vault's root."""


@dataclass
class WorkVaultConfig:
    root: Path | None = None
    current_project: WorkVaultCurrentProjectConfig = field(default_factory=WorkVaultCurrentProjectConfig)
    share_header: str = ""
    """Put above each shared copy; empty means `share-to-relay`'s default."""
    shares: list[WorkVaultShare] = field(default_factory=list)


@dataclass
class VaultConfig:
    """as in, Obsidian vault"""

    main: MainVaultConfig = field(default_factory=MainVaultConfig)
    work: WorkVaultConfig = field(default_factory=WorkVaultConfig)


@dataclass
class TmuxConfig:
    dir_aliases: dict[str, str] = field(default_factory=dict)
    """Directories that tmux window titles name with an alias instead of the first few
    characters of the directory name, keyed by path. Paths may be written with `~`."""


@dataclass
class SlackWatchConfig:
    topics_file: Path | None = None
    """Markdown note saying what you know about; `slackwatch` judges threads against it."""
    reports_dir: Path | None = None
    """Where backtest reports go. They are full of Slack content, so keep it out of any shared repo."""
    mute: list[str] = field(default_factory=list)
    """Channel names to leave out; `*` matches any characters."""
    days: list[str] = field(default_factory=lambda: ["mon", "tue", "wed", "thu", "fri"])
    hours: str = "09:00-18:00"
    """In this machine's time zone."""
    alert_score: int = 75
    max_alerts_per_day: int = 5


@dataclass
class SlackConfig:
    watch: SlackWatchConfig = field(default_factory=SlackWatchConfig)


@dataclass
class EnvTomlConfig:
    computer_name: str = ""
    lemons: LemonsConfig = field(default_factory=LemonsConfig)
    immich: ImmichConfig = field(default_factory=ImmichConfig)
    slack: SlackConfig = field(default_factory=SlackConfig)
    tmux: TmuxConfig = field(default_factory=TmuxConfig)
    vault: VaultConfig = field(default_factory=VaultConfig)


def _expand_user(s: str | None) -> Path | None:
    return Path(s).expanduser() if s else None


def load_env() -> EnvTomlConfig | None:
    if not _ENV_TOML.exists():
        return None
    with _ENV_TOML.open("rb") as f:
        data = tomllib.load(f)

    config = EnvTomlConfig()
    config.computer_name = data.get("computer_name", "")

    lemons_data = data.get("lemons", {})
    config.lemons = LemonsConfig(
        project_targets={
            project_name: target
            for project_name, target_str in lemons_data.get("project-targets", {}).items()
            if (target := _expand_user(target_str))
        },
        auto_memory_paths={
            project_name: path
            for project_name, path_str in lemons_data.get("auto-memory-paths", {}).items()
            if (path := _expand_user(path_str))
        },
    )

    immich_data = data.get("immich", {})
    config.immich = ImmichConfig(
        server_url=immich_data.get("server_url", ""),
        api_key=immich_data.get("api_key", ""),
    )

    watch_data = data.get("slack", {}).get("watch", {})
    default_watch = SlackWatchConfig()
    config.slack = SlackConfig(
        watch=SlackWatchConfig(
            topics_file=_expand_user(watch_data.get("topics-file")),
            reports_dir=_expand_user(watch_data.get("reports-dir")),
            mute=watch_data.get("mute", default_watch.mute),
            days=watch_data.get("days", default_watch.days),
            hours=watch_data.get("hours", default_watch.hours),
            alert_score=watch_data.get("alert-score", default_watch.alert_score),
            max_alerts_per_day=watch_data.get("max-alerts-per-day", default_watch.max_alerts_per_day),
        )
    )

    config.tmux = TmuxConfig(dir_aliases=data.get("tmux", {}).get("dir-aliases", {}))

    vault_data = data.get("vault", {})
    main_vault_data = vault_data.get("main", {})
    config.vault = VaultConfig(
        main=MainVaultConfig(
            root=_expand_user(main_vault_data.get("root")),
            walked_file=_expand_user(main_vault_data.get("walked-file")),
        )
    )

    if work_vault_data := vault_data.get("work", {}):
        config.vault.work = WorkVaultConfig(
            root=_expand_user(work_vault_data.get("root")),
            share_header=work_vault_data.get("share-header", ""),
            shares=[
                WorkVaultShare(source=Path(share["source"]).expanduser(), dest=Path(share["dest"]))
                for share in work_vault_data.get("shares", [])
            ],
        )
        if current_project_data := work_vault_data.get("current-project", {}):
            personal, shared = (_expand_user(current_project_data.get(k)) for k in ("personal", "shared"))
            assert personal and shared
            config.vault.work.current_project = WorkVaultCurrentProjectConfig(personal, shared)

    return config


def env_toml_path() -> Path:
    return _ENV_TOML


def _home_relative(path: Path) -> str:
    """`~/x` for a path under the home directory, so the file stays readable and portable."""
    return f"~/{path.relative_to(Path.home())}" if path.is_relative_to(Path.home()) else str(path)


def _work_vault_table(doc: tomlkit.TOMLDocument) -> ty.Any:
    try:
        return doc["vault"]["work"]  # type: ignore[index]
    except KeyError:
        raise EnvironmentError(f"{_ENV_TOML} has no [vault.work] table; set its root first") from None


def add_work_vault_share(share: WorkVaultShare) -> None:
    """Edits `.env.toml` with tomlkit, which keeps its comments and layout."""
    doc = tomlkit.parse(_ENV_TOML.read_text())
    work = _work_vault_table(doc)
    if "shares" not in work:
        work["shares"] = tomlkit.aot()
    entry = tomlkit.table()
    entry["source"] = _home_relative(share.source)
    entry["dest"] = str(share.dest)
    work["shares"].append(entry)
    _ENV_TOML.write_text(tomlkit.dumps(doc))


def remove_work_vault_share(dest: Path) -> WorkVaultShare | None:
    """Removes the share copied to `dest`, if there is one, and returns it."""
    doc = tomlkit.parse(_ENV_TOML.read_text())
    work = _work_vault_table(doc)
    shares = work.get("shares", [])
    for i, entry in enumerate(shares):
        if Path(entry["dest"]) == dest:
            removed = WorkVaultShare(source=Path(entry["source"]).expanduser(), dest=dest)
            del shares[i]
            if not shares:
                del work["shares"]
            _ENV_TOML.write_text(tomlkit.dumps(doc))
            return removed
    return None


def require_env() -> EnvTomlConfig:
    env = load_env()
    if env is None:
        shutil.copy(_ENV_TEMPLATE, _ENV_TOML)
        raise EnvironmentError(".env.toml did not previously exist; fill it out now and re-run this script")
    return env
