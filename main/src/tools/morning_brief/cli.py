"""One page of what needs you this morning, from Slack, Outlook, GitHub and your own notes."""

import contextlib
import datetime as dt
import fcntl
import logging
import os
import re
import subprocess
import tempfile
import typing as ty
from pathlib import Path

import argh

from tools import env, launchd
from tools.morning_brief import (
    calendar,
    connectors,
    github,
    headline,
    messages,
    model,
    mutes,
    page,
    schedule,
    server,
    todos,
)
from tools.morning_brief.model import Brief, Day, Item, Section

logger = logging.getLogger(__name__)

_Source = ty.Literal["slack", "outlook", "github", "notes"]

_DATED: ty.Final = re.compile(r"(?P<date>\d{4}-\d{2}-\d{2})\.(?:html|json)")


def _sources(config: env.EnvTomlConfig) -> frozenset[_Source]:
    """Refuses a name it doesn't know, since a misspelled one would silently leave a source out."""
    known: dict[str, _Source] = {source: source for source in ty.get_args(_Source)}
    if unknown := [name for name in config.morning_brief.sources if name not in known]:
        raise argh.CommandError(f"sources under [morning-brief] has {unknown}; it can have {list(known)}")
    sources = frozenset(known[name] for name in config.morning_brief.sources)
    if "slack" in sources and not config.me.slack_user_id:
        raise argh.CommandError(f"set slack-user-id under [me] in {env.env_toml_path()}")
    return sources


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
    found: messages.Messages | str | None,
    reminders: todos.Reminders | str | None,
    lemons: Item | None | str,
    next_workday: dt.date,
) -> Section:
    """`found` and `reminders` are None when the user's settings leave their sources out."""
    promises: list[Item] = []
    to_prepare: list[Item] = []
    incomplete: list[str] = []
    if isinstance(found, messages.Messages):
        promises, to_prepare = found.promises, calendar.to_prepare(next_workday, found.events)
    if isinstance(found, str) or (found and any((*found.slack_coverage, *found.email_coverage))):
        incomplete.append("Promises you made may be missing, since not all messages were read.")
    if isinstance(lemons, str):
        incomplete.append("The lemons waiting on you couldn't be counted.")
    due, coming_up, follow_ups = reminders if isinstance(reminders, todos.Reminders) else ([], [], [])
    return Section(
        "Don’t forget",
        (*due, *promises, *to_prepare, *coming_up, *follow_ups),
        failure=reminders if isinstance(reminders, str) else "",
        incomplete=" ".join(incomplete),
        notes=(f"{lemons.title}. {lemons.detail}",) if isinstance(lemons, Item) else (),
    )


class _MessageSections(ty.NamedTuple):
    """Each is None when the user's settings leave its source out."""

    day: Day | None
    slack: Section | None
    email: Section | None


def _message_sections(
    found: messages.Messages | str | None, reach: connectors.Reach, today: dt.date
) -> _MessageSections:
    dms_off = ("Direct messages are off in your settings.",) if not reach.slack_dms else ()
    if found is None:
        return _MessageSections(None, None, None)
    if isinstance(found, str):
        day, slack, email = (
            Day(failure=found),
            Section("Slack", failure=found),
            Section("Email", failure=found),
        )
    else:
        day = Day(calendar.meetings_on(today, found.events), *found.calendar_coverage)
        slack = Section("Slack", tuple(found.slack), *found.slack_coverage, notes=dms_off)
        email = Section("Email", tuple(found.email), *found.email_coverage)
    return _MessageSections(
        day if reach.outlook else None, slack if reach.slack else None, email if reach.outlook else None
    )


def _gather(config: env.EnvTomlConfig, now: dt.datetime) -> Brief:
    """Reads the sources in the user's settings, and nothing else."""
    sources = _sources(config)
    reach = connectors.Reach(
        slack="slack" in sources, slack_dms=config.morning_brief.slack_dms, outlook="outlook" in sources
    )
    today, workdays = now.date(), config.me.workday_numbers()
    next_workday, look_back_days = _next_workday(today, workdays), config.morning_brief.look_back_days
    logger.info("reading %s", ", ".join(sorted(sources)))

    github_section, reminders, lemons, found = None, None, None, None
    if "github" in sources:
        read = _read("GitHub", lambda: github.gather(today, look_back_days=look_back_days))
        github_section = (
            Section("GitHub", failure=read) if isinstance(read, str) else Section("GitHub", tuple(read))
        )
    if "notes" in sources:
        is_first_workday = today.weekday() == min(workdays)
        reminders = _read(
            "your notes", lambda: _reminders(config, today, is_first_workday=is_first_workday)
        )
        lemons = _read("lemonaid", todos.lemons_waiting)
    if reach.tools:
        logger.info("Claude is reading your messages, which takes a minute or two")
        found = _read(
            "your messages",
            lambda: messages.gather(
                now,
                look_back_days=look_back_days,
                next_workday=next_workday,
                reach=reach,
                slack_user_id=config.me.slack_user_id,
            ),
        )

    day, slack, email = _message_sections(found, reach, today)
    dont_forget = _dont_forget(found, reminders, lemons, next_workday)
    sections = [section for section in (slack, email, github_section, dont_forget) if section]
    written = _read("the headline", lambda: headline.write(day, sections))
    return Brief(
        made_at=now,
        headline=headline.without_claude(day) if isinstance(written, str) else written.value,
        day=day,
        slack=slack,
        email=email,
        github=github_section,
        dont_forget=dont_forget,
        settled=found.settled if isinstance(found, messages.Messages) else (),
        cost_usd=sum(
            answer.cost_usd for answer in (found, written) if answer and not isinstance(answer, str)
        ),
    )


def _write(path: Path, text: str) -> None:
    """All at once, so that nothing ever reads half a file. Only the user can read it, since pages and items
    summarize private messages."""
    descriptor, part = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")  # made with mode 0600
    try:
        with open(descriptor, "w") as f:
            f.write(text)
        os.replace(part, path)
    except BaseException:
        os.unlink(part)
        raise


@contextlib.contextmanager
def _only_run(pages_dir: Path) -> ty.Iterator[bool]:
    """Whether this is the only run, for as long as it lasts. The system ends the claim if the run dies."""
    pages_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (pages_dir / ".lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def _saved_today(pages_dir: Path, today: dt.date) -> Brief | None:
    """One that can't be read counts as not made."""
    path = pages_dir / f"{today}.json"
    if not path.exists():
        return None
    try:
        return model.from_json(path.read_text())
    except (ValueError, KeyError, TypeError):
        logger.exception("%s can't be read", path)
        return None


def _page_made_at(pages_dir: Path) -> dt.datetime | None:
    """When the brief on `latest.html` was made."""
    latest = pages_dir / "latest.html"
    return page.made_at(latest.read_text()) if latest.exists() else None


def _is_published(brief: Brief, pages_dir: Path) -> bool:
    """Whether the page shows this brief, drawn after the mutes were last saved. The mutes are saved before
    the page, so a page drawn with older ones is behind."""
    latest, mutes_path = pages_dir / "latest.html", mutes.path(pages_dir)
    if _page_made_at(pages_dir) != brief.made_at:
        return False
    return not mutes_path.exists() or latest.stat().st_mtime_ns >= mutes_path.stat().st_mtime_ns


def _delete_old(pages_dir: Path, today: dt.date, keep_days: int) -> None:
    oldest_kept = f"{today - dt.timedelta(days=keep_days)}"
    for path in pages_dir.iterdir():
        if (dated := _DATED.fullmatch(path.name)) and dated["date"] < oldest_kept:
            logger.info("deleting %s, older than %d days", path, keep_days)
            path.unlink()


def _latest_saved(pages_dir: Path) -> Path | None:
    return max((path for path in pages_dir.glob("*.json") if _DATED.fullmatch(path.name)), default=None)


def _draw(brief: Brief, settings: env.MorningBriefConfig, html: str | None = None) -> Path:
    """`html` is the page already rendered, for a change of mutes; otherwise it is rendered here."""
    if html is None:
        mutes_now = mutes.load(mutes.path(settings.pages_dir))
        html = page.render(brief, items_per_category=settings.items_per_category, mutes=mutes_now)
    latest = settings.pages_dir / "latest.html"
    for path in (settings.pages_dir / f"{brief.made_at:%Y-%m-%d}.html", latest):
        _write(path, html)
    return latest


def _make(config: env.EnvTomlConfig) -> Brief:
    """Gathers today's brief, saves it and draws its page."""
    settings = config.morning_brief
    brief = mutes.with_unique_keys(_gather(config, dt.datetime.now().astimezone()))
    _write(settings.pages_dir / f"{brief.made_at:%Y-%m-%d}.json", model.to_json(brief))
    _delete_old(settings.pages_dir, brief.made_at.date(), settings.keep_days)
    mutes_path = mutes.path(settings.pages_dir)
    _write(mutes_path, mutes.to_json(mutes.kept(mutes.load(mutes_path), brief)))
    _draw(brief, settings)
    logger.info("Claude cost $%.2f at API prices; %d settled", brief.cost_usd, len(brief.settled))
    return brief


@argh.arg("--redraw", help="draw the last brief's page again, without reading anything or calling Claude")
@argh.arg("--show", help="open the page in your browser")
def morning_brief(*, redraw: bool = False, show: bool = False) -> None:
    """Write today's page. Reads the sources in your settings, and sends what it reads to Claude."""
    config = env.require_env()
    settings = config.morning_brief
    with _only_run(settings.pages_dir) as is_only_run:
        if not is_only_run:
            raise argh.CommandError("another run is making the page; that can take two or three minutes")
        if redraw:
            saved = _latest_saved(settings.pages_dir)
            if saved is None:
                raise argh.CommandError(
                    f"no saved brief in {settings.pages_dir}; run morning-brief without --redraw first"
                )
            latest = _draw(model.from_json(saved.read_text()), settings)
        else:
            _make(config)
            latest = settings.pages_dir / "latest.html"
    print(latest)
    if show:
        page_url = server.url(settings.port) if server.answers(settings.port) else str(latest)
        subprocess.run(["open", page_url], check=True)


@contextlib.contextmanager
def _last_brief(settings: env.MorningBriefConfig) -> ty.Iterator[Brief]:
    """The brief on the page, while no run can replace it."""
    with _only_run(settings.pages_dir) as is_only_run:
        if not is_only_run:
            raise argh.CommandError("another run is making the page; that can take two or three minutes")
        made_at = _page_made_at(settings.pages_dir)
        if made_at is None:
            raise argh.CommandError(f"no page in {settings.pages_dir}; run morning-brief first")
        saved = _latest_saved(settings.pages_dir)
        brief = model.from_json(saved.read_text()) if saved else None
        if brief is None or brief.made_at != made_at:
            raise argh.CommandError(
                "the page doesn't show the last brief saved, so its numbers may name other items; "
                "run `morning-brief --redraw`, look again, then mute"
            )
        yield brief


def mute(*numbers: int) -> None:
    """Hide the items with these numbers on the page, until something new happens on them."""
    settings = env.require_env().morning_brief
    with _last_brief(settings) as brief:
        mutes_now = mutes.load(mutes.path(settings.pages_dir))
        on_page = page.numbered(brief)
        if unknown := [n for n in numbers if n not in on_page]:
            raise argh.CommandError(f"the page has no item {unknown[0]}")
        if cannot := [n for n in numbers if not on_page[n].key]:
            raise argh.CommandError(
                f"item {cannot[0]} can't be muted, since nothing tells it apart from another item"
            )
        now = dt.datetime.now().astimezone()
        for n in numbers:
            mutes_now = mutes.mute(mutes_now, on_page[n], now)
        _publish(brief, settings, mutes_now)
        for n in numbers:
            print(f"muted {n}: {on_page[n].title}")


def _publish(brief: Brief, settings: env.MorningBriefConfig, mutes_now: mutes.Mutes) -> None:
    """Saves the mutes and draws the page with them. Rendering first means a failure changes nothing, and a
    page left behind is harmless, since numbers belong to the brief and to each mute; the next scheduled
    start redraws it."""
    html = page.render(brief, items_per_category=settings.items_per_category, mutes=mutes_now)
    _write(mutes.path(settings.pages_dir), mutes.to_json(mutes_now))
    _draw(brief, settings, html)


def _set_checked(
    settings: env.MorningBriefConfig, *, made_at: dt.datetime, number: int, checked: bool
) -> None:
    """Mutes the item for a check and unmutes it for an uncheck, either of them twice as well as once. A retry
    also draws a page that a failed write left behind, so that a check acknowledged is a check shown."""
    try:
        with _last_brief(settings) as brief:
            if brief.made_at != made_at:
                raise server.Refused("a newer brief has been made; reload the page")
            item = page.numbered(brief).get(number)
            if item is None or not item.key:
                raise server.Refused(f"item {number} can't be checked off")
            mutes_now = mutes.load(mutes.path(settings.pages_dir))
            if checked:
                changed = mutes.mute(mutes_now, item, dt.datetime.now().astimezone())
            else:
                mute = mutes_now.by_key.get(item.key)
                changed = mutes.unmute(mutes_now, [mute.number]) if mute else mutes_now
            if changed != mutes_now:
                _publish(brief, settings, changed)
            elif not _is_published(brief, settings.pages_dir):
                _draw(brief, settings)
    except argh.CommandError as refusal:
        raise server.Refused(str(refusal)) from None


def serve() -> None:
    """Show the page on this Mac, with a checkbox on each item that mutes it. The server agent runs this."""
    settings = env.require_env().morning_brief
    server.run(
        settings.pages_dir / "latest.html",
        settings.port,
        lambda *, made_at, number, checked: _set_checked(
            settings, made_at=made_at, number=number, checked=checked
        ),
    )


def muted() -> None:
    """List what is muted, numbered for `unmute`. A mute keeps its number."""
    settings = env.require_env().morning_brief
    listed = sorted(
        mutes.load(mutes.path(settings.pages_dir)).by_key.values(), key=lambda each: each.number
    )
    for each in listed:
        print(f"{each.number}  {each.title}  (since {each.muted_at:%a %b %-d})")
    if not listed:
        print("nothing is muted")


def unmute(*numbers: int) -> None:
    """Show these again, numbered as `muted` lists them."""
    settings = env.require_env().morning_brief
    with _last_brief(settings) as brief:
        mutes_now = mutes.load(mutes.path(settings.pages_dir))
        by_number = {each.number: each for each in mutes_now.by_key.values()}
        if unknown := [n for n in numbers if n not in by_number]:
            raise argh.CommandError(f"nothing is muted as {unknown[0]}; `morning-brief muted` lists them")
        _publish(brief, settings, mutes.unmute(mutes_now, numbers))
        for n in numbers:
            print(f"unmuted {n}: {by_number[n].title}")


def _at(settings: env.MorningBriefConfig) -> dt.time:
    try:
        at = dt.time.fromisoformat(settings.at)
    except ValueError:
        raise argh.CommandError(
            f'at under [morning-brief] is "{settings.at}", not a time like "09:00"'
        ) from None
    if at > schedule.LATEST:
        raise argh.CommandError(f"at under [morning-brief] can be {schedule.LATEST:%H:%M} at the latest")
    return at


def _outcome(brief: Brief) -> str:
    """What to tell the user about a page that was made, without anything from their messages."""
    sources = {
        "Slack": brief.slack,
        "email": brief.email,
        "your calendar": brief.day,
        "GitHub": brief.github,
        "your notes": brief.dont_forget,
    }
    unread = [name for name, read in sources.items() if read and read.failure]
    page_is_ready = f"Your page for {brief.made_at:%A} is ready"
    return (
        f"{page_is_ready}, but {' and '.join(unread)} couldn't be read." if unread else f"{page_is_ready}."
    )


def _finish(brief: Brief, settings: env.MorningBriefConfig) -> None:
    """Draws the page of a run that saved its items and then failed. It costs nothing, so each start may try."""
    try:
        _draw(brief, settings)
    except Exception:
        logger.exception("today's page still can't be drawn")
        return
    if settings.notify:
        schedule.notify(_outcome(brief))


def _make_if_due(config: env.EnvTomlConfig, at: dt.time) -> None:
    settings, now = config.morning_brief, dt.datetime.now().astimezone()
    if not schedule.may_act(now, at=at, workdays=config.me.workday_numbers()):
        return

    tried_path = settings.pages_dir / "last-scheduled"
    saved = _saved_today(settings.pages_dir, now.date())
    if not schedule.needs_reading(
        now,
        at=at,
        last_tried=schedule.read_last_tried(tried_path),
        last_made=saved.made_at if saved else None,
    ):
        if saved and not _is_published(saved, settings.pages_dir):
            _finish(saved, settings)
        return
    if not schedule.is_online():
        logger.info("today's brief is due, but the network is down; trying again in a quarter of an hour")
        return

    _write(tried_path, f"{now.date()}\n")  # before the attempt, so one that fails isn't paid for all day
    try:
        outcome = _outcome(_make(config))
    except Exception:
        logger.exception("today's brief couldn't be made")
        outcome = f"Today's page couldn't be made. {schedule.AGENT.log_path} says why."
    if settings.notify:
        schedule.notify(outcome)


def run_if_due() -> None:
    """Make today's page if it's time and your settings allow it. The launchd agent runs this."""
    config = env.require_env()
    settings = config.morning_brief
    if not settings.scheduled:
        return
    at = _at(settings)
    with _only_run(settings.pages_dir) as is_only_run:
        if is_only_run:  # otherwise a run by hand is under way; the next start sees what it made
            _make_if_due(config, at)


def install() -> None:
    """Install the launchd agents: one that makes a page by itself, if `scheduled` is true in your settings, and
    one that shows the page with checkboxes."""
    config = env.require_env()
    settings, at = config.morning_brief, _at(config.morning_brief)
    _sources(config)  # says now what a scheduled run could only say in its log
    launchd.install(schedule.AGENT)
    print(f"installed {schedule.AGENT.label}; log at {schedule.AGENT.log_path}")
    if settings.scheduled:
        print(f"it makes a page at {at:%H:%M} on {', '.join(config.me.workdays)}")
    else:
        print(
            f"it does nothing until you set scheduled = true under [morning-brief] in {env.env_toml_path()}"
        )
    launchd.install(server.AGENT)  # restarts a running one, so it takes a new port
    print(f"installed {server.AGENT.label}; the page is at {server.url(settings.port)}")
    _redraw_for_checkboxes(settings)


def _redraw_for_checkboxes(settings: env.MorningBriefConfig) -> None:
    """Draws the last page again, since one drawn before checkboxes existed has none."""
    with _only_run(settings.pages_dir) as is_only_run:
        saved = _latest_saved(settings.pages_dir)
        if saved is None:
            return
        if not is_only_run:  # a scheduled start holds the lock too, and it may draw nothing
            print(
                "a run holds the page now; once it ends, run `morning-brief --redraw` to add the checkboxes"
            )
            return
        _draw(model.from_json(saved.read_text()), settings)
        print("drew the last page again, with checkboxes")


def uninstall() -> None:
    """Remove the launchd agents. Your pages and settings stay."""
    for agent in (schedule.AGENT, server.AGENT):
        print(f"removed {agent.label}" if launchd.uninstall(agent) else f"{agent.label} wasn't installed")


def cli() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    parser = argh.ArghParser()
    parser.set_default_command(morning_brief)
    parser.add_commands([mute, muted, unmute, serve, run_if_due, install, uninstall])
    parser.dispatch()
