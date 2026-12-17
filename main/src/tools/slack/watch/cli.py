"""Finds Slack threads you should speak into or know about. For now it only replays a past period."""

import datetime as dt
import logging
import typing as ty
from pathlib import Path

import argh

from tools import env
from tools.slack import api
from tools.slack.threads import SlackReader
from tools.slack.watch import report, store, topics
from tools.slack.watch.backtest import run_backtest
from tools.slack.watch.replay import AlertPolicy, WorkingTime

_WEEKDAYS: ty.Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _working_time(config: env.SlackWatchConfig) -> WorkingTime:
    start, end = (dt.time.fromisoformat(clock.strip()) for clock in config.hours.split("-"))
    return WorkingTime(frozenset(_WEEKDAYS.index(day.lower()) for day in config.days), start, end)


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
    config = env.require_env().slack.watch
    if config.topics_file is None or config.reports_dir is None:
        raise argh.CommandError(
            f"set topics-file and reports-dir under [slack.watch] in {env.env_toml_path()}"
        )

    ends = _midnight(until) if until else dt.datetime.now().astimezone()
    starts = _midnight(since) if since else ends - dt.timedelta(days=days)
    result = run_backtest(
        reader=SlackReader(api.load_session()),
        since=starts,
        until=ends,
        note=topics.load(config.topics_file),
        mute=config.mute,
        working=_working_time(config),
        policy=AlertPolicy(config.alert_score, config.max_alerts_per_day),
        store_path=store.DEFAULT_PATH,
    )
    report_path = _report_path(config.reports_dir, starts, ends, now=dt.datetime.now())
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("x") as f:  # never over an earlier report
        f.write(report.render(result))
    print(f"{len(result.alerts)} alerts; report in {report_path}")


def cli() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    argh.dispatch_commands([backtest])
