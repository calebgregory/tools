"""Finds Slack threads you should speak into or know about. It doesn't alert yet: it keeps a list in open.md."""

import datetime as dt
import logging
import typing as ty
from pathlib import Path

import argh

from tools import env, launchd
from tools.slack import api
from tools.slack import threads as slack_threads
from tools.slack.watch import items, judge, live, report, state, store, topics
from tools.slack.watch.backtest import run_backtest
from tools.slack.watch.replay import AlertPolicy, WorkingTime


def _working_time(config: env.SlackWatchConfig, me: env.MeConfig) -> WorkingTime:
    start, end = (dt.time.fromisoformat(clock.strip()) for clock in config.hours.split("-"))
    return WorkingTime(me.workday_numbers(), start, end)


def _midnight(date: str) -> dt.datetime:
    return dt.datetime.combine(dt.date.fromisoformat(date), dt.time()).astimezone()


def _report_path(reports_dir: Path, since: dt.datetime, until: dt.datetime, now: dt.datetime) -> Path:
    """Named for when it ran too, so a rerun never replaces a report the user has marked up."""
    return reports_dir / f"backtest-{since:%Y-%m-%d}-to-{until:%Y-%m-%d}-run-{now:%Y%m%dT%H%M%S-%f}.md"


@argh.arg("--days", help="how far back to go, when --since isn't given")
@argh.arg("--since", help="first day, YYYY-MM-DD")
@argh.arg("--until", help="day to stop before, YYYY-MM-DD; now if not given")
def backtest(*, days: int = 30, since: str = "", until: str = "") -> None:
    """Replay a past period and report what would have alerted you. Sends message text to Claude."""
    environment = env.require_env()
    config, me = environment.slack.watch, environment.me
    if me.topics_file is None or config.reports_dir is None:
        raise argh.CommandError(
            f"set topics-file under [me] and reports-dir under [slack.watch] in {env.env_toml_path()}"
        )

    ends = _midnight(until) if until else dt.datetime.now().astimezone()
    starts = _midnight(since) if since else ends - dt.timedelta(days=days)
    result = run_backtest(
        slack=slack_threads.Slack(api.load_session()),
        since=starts,
        until=ends,
        note=topics.load(me.topics_file),
        mute=config.mute,
        working=_working_time(config, me),
        policy=AlertPolicy(config.alert_score, config.max_alerts_per_day),
        store_path=store.DEFAULT_PATH,
    )
    report_path = _report_path(config.reports_dir, starts, ends, now=dt.datetime.now())
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("x") as f:  # never over an earlier report
        f.write(report.render(result))
    print(f"{len(result.alerts)} alerts; report in {report_path}")


_OPEN_NOTE_NAME: ty.Final = "open.md"
_ITEMS_LOOK_BACK: ty.Final = dt.timedelta(days=5)
_AGENT: ty.Final = launchd.Agent(
    command="slackwatch",
    arguments=("check", "--scheduled"),
    starts={"StartInterval": 900},
    path=launchd.TOOLS_PATH,
)


@argh.arg("--scheduled", help="do nothing outside your workdays and hours; the launchd agent passes this")
@argh.arg("--no-alerts", help="accepted for the morning brief; this version never alerts")
def check(*, scheduled: bool = False, no_alerts: bool = False) -> None:
    """Judge the threads with new messages since the last check, and rewrite open.md."""
    environment = env.require_env()
    config, me = environment.slack.watch, environment.me
    if me.topics_file is None or config.reports_dir is None:
        raise argh.CommandError(
            f"set topics-file under [me] and reports-dir under [slack.watch] in {env.env_toml_path()}"
        )

    now = dt.datetime.now().astimezone()
    if scheduled and not _working_time(config, me).includes(now):
        return
    with state.only_run(state.DEFAULT_DIR) as may_run:
        if not may_run:
            print("another check is running")
            return
        note = topics.load(me.topics_file)
        slack = slack_threads.Slack(api.load_session())
        prompt_version = judge.prompt_version(note, slack_threads.user_name(slack, slack.session.user_id))
        open_note = config.reports_dir / _OPEN_NOTE_NAME
        checked = live.check(
            slack,
            state.DEFAULT_PATH,
            store.open_cache(store.DEFAULT_PATH, prompt_version),
            note,
            config.mute,
            now,
        )
        final = live.publish(checked, state.DEFAULT_PATH, open_note, now)
    n_open = sum(item.state == "open" for item in final)
    print(
        f"{checked.n_threads} threads judged, {n_open} open items, ${checked.cost_usd:.2f}; see {open_note}"
    )


@argh.arg("--since", help="ISO time, 5 days ago by default; open items come whatever their age")
@argh.arg("--json", help="the only output this version has")
def items_(*, since: str = "", json: bool = False) -> None:
    """Print, as JSON, every open item and any other that changed since --since. The morning brief reads it."""
    start = (
        dt.datetime.fromisoformat(since).astimezone()
        if since
        else dt.datetime.now().astimezone() - _ITEMS_LOOK_BACK
    )
    print(
        items.as_json(
            state.load_items(state.DEFAULT_PATH), start, state.last_checked_at(state.DEFAULT_PATH)
        )
    )


def install() -> None:
    """Run `slackwatch check --scheduled` every 15 minutes; it does nothing outside your hours."""
    launchd.install(_AGENT)
    print(f"installed {_AGENT.label}; log at {_AGENT.log_path}")


def uninstall() -> None:
    """Stop the scheduled checks. Your items and settings stay."""
    print(f"removed {_AGENT.label}" if launchd.uninstall(_AGENT) else f"{_AGENT.label} wasn't installed")


def cli() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    argh.dispatch_commands([backtest, check, argh.named("items")(items_), install, uninstall])
