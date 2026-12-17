"""One page of what needs you this morning, from Slack, Outlook, GitHub and your own notes."""

import datetime as dt
import logging
import re
import subprocess
import typing as ty
from pathlib import Path

import argh

from tools import env
from tools.morning_brief import calendar, github, headline, messages, model, page, todos
from tools.morning_brief.model import Brief, Day, Item, Section

logger = logging.getLogger(__name__)

_DATED: ty.Final = re.compile(r"(?P<date>\d{4}-\d{2}-\d{2})\.(?:html|json)")


def _next_workday(today: dt.date, workdays: frozenset[int]) -> dt.date:
    coming_days = (today + dt.timedelta(days=n) for n in range(1, 8))
    return next(day for day in coming_days if day.weekday() in workdays)


def _read[T](what: str, read: ty.Callable[[], T]) -> T | str:
    """What `read` returns, or why it failed, so one broken source doesn't cost the user the page."""
    try:
        return read()
    except Exception as error:
        logger.exception("%s couldn't be read", what)
        return f"{type(error).__name__}, see the log"


def _reminders(config: env.EnvTomlConfig, today: dt.date, *, is_first_workday: bool) -> todos.Reminders:
    brief, vault = config.morning_brief, config.vault.work
    project_dir = vault.current_project.personal
    paths = [*brief.todo_files, *([project_dir / "todo.md"] if project_dir else [])]
    note = todos.latest_daily_note(brief.daily_notes_dir, today) if brief.daily_notes_dir else None
    return todos.remind(
        {path: path.read_text() for path in dict.fromkeys(paths)},
        (note, note.read_text()) if note else None,
        today,
        is_first_workday=is_first_workday,
        vault_root=vault.root,
    )


def _dont_forget(
    found: messages.Messages | str,
    reminders: todos.Reminders | str,
    lemons: Item | None | str,
    next_workday: dt.date,
) -> Section:
    promises, to_prepare = (
        ([], [])
        if isinstance(found, str)
        else (found.promises, calendar.to_prepare(next_workday, found.events))
    )
    due, coming_up, follow_ups = ([], [], []) if isinstance(reminders, str) else reminders
    has_all_promises = not isinstance(found, str) and not any(
        (*found.slack_coverage, *found.email_coverage)
    )
    incomplete = [
        *(
            []
            if has_all_promises
            else ["Promises you made may be missing, since not all messages were read."]
        ),
        *(["The lemons waiting on you couldn't be counted."] if isinstance(lemons, str) else []),
    ]
    return Section(
        "Don’t forget",
        (*due, *promises, *to_prepare, *coming_up, *follow_ups),
        failure=reminders if isinstance(reminders, str) else "",
        incomplete=" ".join(incomplete),
        notes=(f"{lemons.title}. {lemons.detail}",) if isinstance(lemons, Item) else (),
    )


def _gather(config: env.EnvTomlConfig, now: dt.datetime) -> Brief:
    today, workdays = now.date(), config.me.workday_numbers()
    next_workday, look_back_days = _next_workday(today, workdays), config.morning_brief.look_back_days

    logger.info("reading GitHub and your notes")
    pull_requests = _read("GitHub", lambda: github.gather(today, look_back_days=look_back_days))
    is_first_workday = today.weekday() == min(workdays)
    reminders = _read("your notes", lambda: _reminders(config, today, is_first_workday=is_first_workday))
    lemons = _read("lemonaid", todos.lemons_waiting)
    logger.info("reading Slack and Outlook with Claude, which takes a minute or two")
    found = _read(
        "Slack and Outlook",
        lambda: messages.gather(
            now,
            look_back_days=look_back_days,
            next_workday=next_workday,
            slack_user_id=config.me.slack_user_id,
        ),
    )

    if isinstance(found, str):
        day, slack, email = (
            Day(failure=found),
            Section("Slack", failure=found),
            Section("Email", failure=found),
        )
    else:
        day = Day(calendar.meetings_on(today, found.events), *found.calendar_coverage)
        slack = Section("Slack", tuple(found.slack), *found.slack_coverage)
        email = Section("Email", tuple(found.email), *found.email_coverage)
    github_section = (
        Section("GitHub", failure=pull_requests)
        if isinstance(pull_requests, str)
        else Section("GitHub", tuple(pull_requests))
    )
    dont_forget = _dont_forget(found, reminders, lemons, next_workday)

    written = _read(
        "the headline", lambda: headline.write(day, [slack, email, github_section, dont_forget])
    )
    return Brief(
        made_at=now,
        headline=headline.without_claude(day) if isinstance(written, str) else written.value,
        day=day,
        slack=slack,
        email=email,
        github=github_section,
        dont_forget=dont_forget,
        settled=() if isinstance(found, str) else found.settled,
        cost_usd=sum(answer.cost_usd for answer in (found, written) if not isinstance(answer, str)),
    )


def _write(path: Path, text: str) -> None:
    path.touch(mode=0o600)  # pages and items summarize private messages
    path.write_text(text)


def _delete_old(pages_dir: Path, today: dt.date, keep_days: int) -> None:
    oldest_kept = f"{today - dt.timedelta(days=keep_days)}"
    for path in pages_dir.iterdir():
        if (dated := _DATED.fullmatch(path.name)) and dated["date"] < oldest_kept:
            logger.info("deleting %s, older than %d days", path, keep_days)
            path.unlink()


def _latest_saved(pages_dir: Path) -> Path:
    saved = [path for path in pages_dir.glob("*.json") if _DATED.fullmatch(path.name)]
    if not saved:
        raise argh.CommandError(f"no saved brief in {pages_dir}; run morning-brief without --redraw first")
    return max(saved)


@argh.arg("--redraw", help="draw the last brief's page again, without reading anything or calling Claude")
@argh.arg("--show", help="open the page in your browser")
def morning_brief(*, redraw: bool = False, show: bool = False) -> None:
    """Write today's page. Reads your Slack, Outlook and GitHub, and sends what it reads to Claude."""
    config = env.require_env()
    settings = config.morning_brief
    pages_dir = settings.pages_dir
    if redraw:
        brief = model.from_json(_latest_saved(pages_dir).read_text())
    else:
        if not config.me.slack_user_id:
            raise argh.CommandError(f"set slack-user-id under [me] in {env.env_toml_path()}")
        pages_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        brief = _gather(config, dt.datetime.now().astimezone())
        _write(pages_dir / f"{brief.made_at:%Y-%m-%d}.json", model.to_json(brief))
        _delete_old(pages_dir, brief.made_at.date(), settings.keep_days)
        logger.info("Claude cost $%.2f at API prices; %d settled", brief.cost_usd, len(brief.settled))

    html = page.render(brief, items_per_category=settings.items_per_category)
    latest = pages_dir / "latest.html"
    for path in (pages_dir / f"{brief.made_at:%Y-%m-%d}.html", latest):
        _write(path, html)
    print(latest)
    if show:
        subprocess.run(["open", str(latest)], check=True)


def cli() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    argh.dispatch_command(morning_brief)
