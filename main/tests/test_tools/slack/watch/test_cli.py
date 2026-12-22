import datetime as dt
from pathlib import Path

import argh
import pytest

from tools import env
from tools.slack import api
from tools.slack.watch import cli


def test_a_rerun_gets_its_own_report() -> None:
    since, until = dt.datetime(2026, 1, 1), dt.datetime(2026, 1, 31)

    first, second = (
        cli._report_path(Path("/reports"), since, until, now=dt.datetime(2026, 2, 1, 9, 0, 0, microsecond))
        for microsecond in (0, 1)
    )

    assert first == Path("/reports/backtest-2026-01-01-to-2026-01-31-run-20260201T090000-000000.md")
    assert first != second


def test_refuses_before_reading_slack_when_there_is_nowhere_to_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = env.EnvTomlConfig(
        me=env.MeConfig(topics_file=Path("/topics.md")),
        slack=env.SlackConfig(watch=env.SlackWatchConfig(reports_dir=None)),
    )
    monkeypatch.setattr(env, "require_env", lambda: config)
    monkeypatch.setattr(api, "load_session", lambda: pytest.fail("read the Slack session"))

    with pytest.raises(argh.CommandError, match="reports-dir"):
        cli.backtest()


def test_a_scheduled_check_outside_working_hours_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    watch = env.SlackWatchConfig(reports_dir=Path("/reports"), hours="00:00-00:00")
    config = env.EnvTomlConfig(
        me=env.MeConfig(topics_file=Path("/topics.md")), slack=env.SlackConfig(watch=watch)
    )
    monkeypatch.setattr(env, "require_env", lambda: config)
    monkeypatch.setattr(api, "load_session", lambda: pytest.fail("read the Slack session"))

    cli.check(scheduled=True)
