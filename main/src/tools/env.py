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


_WEEKDAYS: ty.Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass
class MeConfig:
    """What more than one tool needs to know about the user."""

    topics_file: Path | None = None
    """Markdown note saying what you know about and want to hear about."""
    slack_user_id: str = ""
    """Such as `U0123ABCD`; `lemonaid slack status` prints it."""
    workdays: list[str] = field(default_factory=lambda: ["mon", "tue", "wed", "thu", "fri"])

    def workday_numbers(self) -> frozenset[int]:
        """As `date.weekday()` counts them, from Monday at 0."""
        return frozenset(_WEEKDAYS.index(day.lower()) for day in self.workdays)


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
    reports_dir: Path | None = None
    """Where backtest reports go. They are full of Slack content, so keep it out of any shared repo."""
    mute: list[str] = field(default_factory=list)
    """Channel names to leave out; `*` matches any characters."""
    hours: str = "09:00-18:00"
    """In this machine's time zone."""
    alert_score: int = 75
    max_alerts_per_day: int = 5


@dataclass
class SlackConfig:
    watch: SlackWatchConfig = field(default_factory=SlackWatchConfig)


@dataclass
class MorningBriefConfig:
    todo_files: list[Path] = field(default_factory=list)
    """The current project's `todo.md` is read too, when `[vault.work.current-project]` is set."""
    daily_notes_dir: Path | None = None
    """Holds `YYYY/YYYY-MM-DD.md` notes; unchecked items under a `**Follow-ups:**` line are read."""
    pages_dir: Path = field(default_factory=lambda: Path.home() / ".local/state/morning-brief")
    """The pages summarize private messages, so keep it out of synced folders and public repos."""
    keep_days: int = 30
    look_back_days: int = 5
    items_per_category: int = 5
    sources: list[str] = field(default_factory=lambda: ["slack", "outlook", "github", "notes"])
    """What a brief reads. Leave one out and it is never read, scheduled or by hand."""
    slack_dms: bool = False
    """Whether a brief may read direct messages, group ones included."""
    scheduled: bool = False
    """Whether `morning-brief install`'s agent may make a brief by itself."""
    at: str = "09:00"
    """When a scheduled brief is made, in this machine's time zone, on your workdays."""
    notify: bool = True
    """Whether a scheduled brief ends in a macOS notification."""
    port: int = 8765
    """The port, on 127.0.0.1, of the server that shows the page with a checkbox on each item."""


@dataclass
class EnvTomlConfig:
    computer_name: str = ""
    me: MeConfig = field(default_factory=MeConfig)
    lemons: LemonsConfig = field(default_factory=LemonsConfig)
    immich: ImmichConfig = field(default_factory=ImmichConfig)
    morning_brief: MorningBriefConfig = field(default_factory=MorningBriefConfig)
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

    me_data = data.get("me", {})
    config.me = MeConfig(
        topics_file=_expand_user(me_data.get("topics-file")),
        slack_user_id=me_data.get("slack-user-id", ""),
        workdays=me_data.get("workdays", MeConfig().workdays),
    )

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

    brief_data = data.get("morning-brief", {})
    default_brief = MorningBriefConfig()
    config.morning_brief = MorningBriefConfig(
        todo_files=[Path(path).expanduser() for path in brief_data.get("todo-files", [])],
        daily_notes_dir=_expand_user(brief_data.get("daily-notes-dir")),
        pages_dir=_expand_user(brief_data.get("pages-dir")) or default_brief.pages_dir,
        keep_days=brief_data.get("keep-days", default_brief.keep_days),
        look_back_days=brief_data.get("look-back-days", default_brief.look_back_days),
        items_per_category=brief_data.get("items-per-category", default_brief.items_per_category),
        sources=brief_data.get("sources", default_brief.sources),
        slack_dms=brief_data.get("slack-dms", default_brief.slack_dms),
        scheduled=brief_data.get("scheduled", default_brief.scheduled),
        at=brief_data.get("at", default_brief.at),
        notify=brief_data.get("notify", default_brief.notify),
        port=brief_data.get("port", default_brief.port),
    )

    watch_data = data.get("slack", {}).get("watch", {})
    default_watch = SlackWatchConfig()
    config.slack = SlackConfig(
        watch=SlackWatchConfig(
            reports_dir=_expand_user(watch_data.get("reports-dir")),
            mute=watch_data.get("mute", default_watch.mute),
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
