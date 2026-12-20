import contextlib
import datetime as dt
import os
import threading
import typing as ty
from pathlib import Path

import argh
import pytest
from tools import env
from tools.claude import Answer
from tools.morning_brief import cli, github, headline, messages, model, page, schedule, todos
from tools.morning_brief.coverage import Coverage
from tools.morning_brief.model import Section

from .shared import MADE_AT, brief


def _config(tmp_path: Path, *, slack_user_id: str = "U1", **settings: ty.Any) -> env.EnvTomlConfig:
    return env.EnvTomlConfig(
        me=env.MeConfig(slack_user_id=slack_user_id, workdays=["mon", "tue", "wed", "thu"]),
        morning_brief=env.MorningBriefConfig(pages_dir=tmp_path / "pages", **settings),
    )


@pytest.mark.parametrize(
    ("today", "expected"),
    [("2026-12-16", "2026-12-17"), ("2026-12-17", "2026-12-21")],
    ids=["midweek", "before a long weekend"],
)
def test_next_workday_skips_days_off(today: str, expected: str) -> None:
    monday_to_thursday = frozenset(range(4))

    assert f"{cli._next_workday(dt.date.fromisoformat(today), monday_to_thursday)}" == expected


def test_the_page_says_so_when_every_source_is_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*_args: object, **_kwargs: object) -> None:
        raise ConnectionError("secret detail")

    for module, name in (
        (github, "gather"), (messages, "gather"), (headline, "write"),
        (todos, "remind"), (todos, "lemons_waiting"),
    ):  # fmt: skip
        monkeypatch.setattr(module, name, down)

    result = cli._gather(_config(tmp_path), MADE_AT)

    sources = (result.day, result.slack, result.email, result.github, result.dont_forget)
    assert {source.failure for source in sources if source} == {"ConnectionError, see the log"}
    assert result.headline == "Here is what needs you."


def test_redraw_uses_the_last_saved_items(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(tmp_path)
    pages_dir = config.morning_brief.pages_dir
    pages_dir.mkdir()
    for day, text in ((MADE_AT - dt.timedelta(days=1), "Yesterday."), (MADE_AT, "Today.")):
        saved = model.to_json(brief(made_at=day, headline=text))
        (pages_dir / f"{day:%Y-%m-%d}.json").write_text(saved)
    monkeypatch.setattr(env, "require_env", lambda: config)
    monkeypatch.setattr(cli, "_gather", lambda *_: pytest.fail("read the sources again"))

    cli.morning_brief(redraw=True)

    assert "Today." in (pages_dir / "latest.html").read_text()
    assert (pages_dir / "latest.html").stat().st_mode & 0o077 == 0


def test_redraw_without_a_saved_brief_says_what_to_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(env, "require_env", lambda: _config(tmp_path))

    with pytest.raises(argh.CommandError, match="without --redraw"):
        cli.morning_brief(redraw=True)


def test_deletes_only_its_own_old_files(tmp_path: Path) -> None:
    old, kept = ["2026-11-01.html", "2026-11-01.json"], ["2026-12-01.html", "2026-01-01.txt", "latest.html"]
    for name in [*old, *kept]:
        (tmp_path / name).touch()

    cli._delete_old(tmp_path, MADE_AT.date(), keep_days=30)

    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(kept)


def test_dont_forget_says_when_promises_may_be_missing() -> None:
    found = messages.Messages([], [], [], [], (), Coverage(), Coverage(incomplete="x"), Coverage(), 0.0)
    nothing = todos.Reminders([], [], [])

    partly_read = cli._dont_forget(found, nothing, None, MADE_AT.date())
    read = cli._dont_forget(found._replace(email_coverage=Coverage()), nothing, None, MADE_AT.date())

    assert partly_read.incomplete.startswith("Promises you made may be missing")
    assert read.incomplete == ""


def test_asks_for_the_slack_user_before_reading_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(env, "require_env", lambda: _config(tmp_path, slack_user_id=""))
    monkeypatch.setattr(github, "gather", lambda *_, **__: pytest.fail("read GitHub"))

    with pytest.raises(argh.CommandError, match="slack-user-id"):
        cli.morning_brief()


def test_a_misspelled_source_is_refused(tmp_path: Path) -> None:
    with pytest.raises(argh.CommandError, match="slak"):
        cli._sources(_config(tmp_path, sources=["slak", "github"]))


def test_only_the_sources_in_the_settings_are_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(github, "gather", lambda *_, **__: [])
    monkeypatch.setattr(messages, "gather", lambda *_, **__: pytest.fail("had Claude read messages"))
    monkeypatch.setattr(todos, "remind", lambda *_, **__: pytest.fail("read the notes"))
    monkeypatch.setattr(todos, "lemons_waiting", lambda: pytest.fail("counted lemons"))
    monkeypatch.setattr(headline, "write", lambda *_: Answer("Quiet.", 0.0))

    result = cli._gather(_config(tmp_path, sources=["github"], slack_user_id=""), MADE_AT)

    assert (result.day, result.slack, result.email) == (None, None, None)
    assert result.github == Section("GitHub") and result.dont_forget == Section("Don’t forget")


@pytest.mark.parametrize("slack_dms", [True, False])
def test_direct_messages_are_read_only_when_the_settings_say_so(
    slack_dms: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[ty.Any] = []

    def gather(*_: object, **kwargs: ty.Any) -> messages.Messages:
        asked.append(kwargs["reach"])
        return messages.Messages([], [], [], [], (), Coverage(), Coverage(), Coverage(), 0.0)

    monkeypatch.setattr(messages, "gather", gather)
    monkeypatch.setattr(headline, "write", lambda *_: Answer("Quiet.", 0.0))

    result = cli._gather(_config(tmp_path, sources=["slack"], slack_dms=slack_dms), MADE_AT)

    assert [(reach.slack, reach.slack_dms, reach.outlook) for reach in asked] == [(True, slack_dms, False)]
    assert result.slack is not None and bool(result.slack.notes) is not slack_dms
    assert (result.day, result.email) == (None, None)


def test_direct_messages_are_off_unless_the_user_turns_them_on() -> None:
    assert env.MorningBriefConfig().slack_dms is False and env.MorningBriefConfig().scheduled is False


class _Ran(ty.NamedTuple):
    made: list[str]
    notified: list[str]


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch) -> _Ran:
    """Records what a scheduled run did, in place of a real brief, network and notification."""
    record = _Ran([], [])

    def gather(*_: object) -> model.Brief:
        record.made.append("a brief")
        return brief(github=Section("GitHub", failure="secret detail"))

    monkeypatch.setattr(cli, "_gather", gather)
    monkeypatch.setattr(schedule, "may_act", lambda *_, **__: True)
    monkeypatch.setattr(schedule, "needs_reading", lambda *_, last_tried, **__: last_tried is None)
    monkeypatch.setattr(schedule, "is_online", lambda: True)
    monkeypatch.setattr(schedule, "notify", record.notified.append)
    return record


def test_a_scheduled_run_makes_one_page_and_says_what_is_missing(
    ran: _Ran, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(env, "require_env", lambda: _config(tmp_path, scheduled=True))

    cli.run_if_due()
    cli.run_if_due()

    assert ran.made == ["a brief"]
    assert ran.notified == ["Your page for Thursday is ready, but GitHub couldn't be read."]
    assert (tmp_path / "pages/latest.html").exists()


def test_a_scheduled_run_that_fails_says_so_once(
    ran: _Ran, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise ValueError("secret detail")

    monkeypatch.setattr(env, "require_env", lambda: _config(tmp_path, scheduled=True))
    monkeypatch.setattr(cli, "_gather", fail)

    cli.run_if_due()
    cli.run_if_due()

    [message] = ran.notified
    assert "couldn't be made" in message and "secret" not in message


def test_nothing_runs_by_itself_until_the_settings_allow_it(
    ran: _Ran, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(env, "require_env", lambda: _config(tmp_path))

    cli.run_if_due()

    assert ran == _Ran([], []) and not (tmp_path / "pages").exists()


def test_a_run_without_a_network_leaves_the_day_to_the_next_one(
    ran: _Ran, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    online = iter([False, True])
    monkeypatch.setattr(env, "require_env", lambda: _config(tmp_path, scheduled=True, notify=False))
    monkeypatch.setattr(schedule, "is_online", lambda: next(online))

    cli.run_if_due()
    after_first = list(ran.made)
    cli.run_if_due()

    assert (after_first, ran.made, ran.notified) == ([], ["a brief"], [])


def test_two_scheduled_runs_at_once_make_one_page(
    ran: _Ran, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first waits at the network check, after it found the brief due, until the second has finished."""
    first_is_waiting, second_is_done = threading.Event(), threading.Event()

    def is_online() -> bool:
        first_is_waiting.set()
        return second_is_done.wait(timeout=10)

    monkeypatch.setattr(env, "require_env", lambda: _config(tmp_path, scheduled=True))
    monkeypatch.setattr(schedule, "is_online", is_online)

    first = threading.Thread(target=cli.run_if_due)
    first.start()
    assert first_is_waiting.wait(timeout=10)
    cli.run_if_due()
    second_is_done.set()
    first.join(timeout=10)

    assert ran.made == ["a brief"]


def test_a_run_by_hand_and_a_scheduled_one_do_not_overlap(
    ran: _Ran, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path, scheduled=True)
    monkeypatch.setattr(env, "require_env", lambda: config)

    with cli._only_run(config.morning_brief.pages_dir) as is_only_run:
        cli.run_if_due()
        with pytest.raises(argh.CommandError, match="another run"):
            cli.morning_brief()
    made_meanwhile = list(ran.made)
    cli.morning_brief()
    cli.morning_brief()

    assert is_only_run and made_meanwhile == []
    assert len(ran.made) == 2  # by hand, as often as the user likes


@pytest.mark.parametrize("days_ago", [0, 1])
def test_a_brief_that_cannot_be_read_does_not_stop_the_schedule(
    days_ago: int, ran: _Ran, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path, scheduled=True)
    pages_dir = config.morning_brief.pages_dir
    pages_dir.mkdir()
    (pages_dir / f"{dt.date.today() - dt.timedelta(days=days_ago)}.json").write_text('{"made_at": "20')
    monkeypatch.setattr(env, "require_env", lambda: config)

    cli.run_if_due()

    assert ran.made == ["a brief"]


def test_an_interrupted_write_leaves_the_old_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupted(*_: object) -> None:
        raise KeyboardInterrupt

    path = tmp_path / "latest.html"
    cli._write(path, "old")
    monkeypatch.setattr(os, "replace", interrupted)

    with pytest.raises(KeyboardInterrupt):
        cli._write(path, "new")

    assert path.read_text() == "old" and list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize(
    ("at", "refusal"),
    [("23:45", None), ("00:00", None), ("23:46", "23:45 at the latest"), ("nine", "not a time")],
)
def test_the_time_has_to_be_one_the_agent_can_keep(at: str, refusal: str | None, tmp_path: Path) -> None:
    settings = _config(tmp_path, at=at).morning_brief

    with pytest.raises(argh.CommandError, match=refusal) if refusal else contextlib.nullcontext():
        cli._at(settings)


def test_the_latest_time_is_the_agents_last_start_of_the_day() -> None:
    minutes = [start["Minute"] for start in schedule.AGENT.starts["StartCalendarInterval"]]

    assert dt.time(23, max(minutes)) == schedule.LATEST


def test_a_redraw_never_replaces_a_page_that_is_being_made(
    ran: _Ran, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The redraw starts while a scheduled run is making today's page, when yesterday's is still the last."""
    config = _config(tmp_path, scheduled=True)
    pages_dir = config.morning_brief.pages_dir
    pages_dir.mkdir()
    yesterday = MADE_AT - dt.timedelta(days=1)
    saved = model.to_json(brief(made_at=yesterday, headline="Yesterday."))
    (pages_dir / f"{yesterday:%Y-%m-%d}.json").write_text(saved)
    is_making, redraw_was_tried = threading.Event(), threading.Event()

    def gather(*_: object) -> model.Brief:
        is_making.set()
        redraw_was_tried.wait(timeout=10)
        return brief(headline="Today.")

    monkeypatch.setattr(env, "require_env", lambda: config)
    monkeypatch.setattr(cli, "_gather", gather)

    scheduled = threading.Thread(target=cli.run_if_due)
    scheduled.start()
    assert is_making.wait(timeout=10)
    with pytest.raises(argh.CommandError, match="another run"):
        cli.morning_brief(redraw=True)
    redraw_was_tried.set()
    scheduled.join(timeout=10)

    assert "Today." in (pages_dir / "latest.html").read_text()


def test_a_page_that_could_not_be_drawn_is_drawn_later_from_its_items(
    ran: _Ran, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object, **__: object) -> str:
        raise ValueError("broken template")

    config = _config(tmp_path, scheduled=True)
    now = dt.datetime.now().astimezone()
    made: list[str] = []

    def gather(*_: object) -> model.Brief:
        made.append("a brief")
        return brief(made_at=now)

    monkeypatch.setattr(env, "require_env", lambda: config)
    monkeypatch.setattr(cli, "_gather", gather)
    monkeypatch.setattr(schedule, "needs_reading", lambda *_, last_made, **__: last_made is None)

    with monkeypatch.context() as while_broken:
        while_broken.setattr(page, "render", broken)
        with pytest.raises(ValueError, match="broken"):
            cli.morning_brief()
        cli.run_if_due()
    notified_while_broken = list(ran.notified)
    cli.run_if_due()
    cli.run_if_due()

    assert (config.morning_brief.pages_dir / "latest.html").exists()
    assert made == ["a brief"]  # never paid for again
    assert notified_while_broken == []
    assert ran.notified == [f"Your page for {now:%A} is ready."]


def test_nothing_is_drawn_or_announced_outside_the_scheduled_time(
    ran: _Ran, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even a page that only has to be drawn waits for a workday and the set time."""
    config = _config(tmp_path, scheduled=True)
    pages_dir, now = config.morning_brief.pages_dir, dt.datetime.now().astimezone()
    pages_dir.mkdir()
    (pages_dir / f"{now:%Y-%m-%d}.json").write_text(model.to_json(brief(made_at=now)))
    monkeypatch.setattr(env, "require_env", lambda: config)
    monkeypatch.setattr(schedule, "may_act", lambda *_, **__: False)

    cli.run_if_due()

    assert ran == _Ran([], []) and not (pages_dir / "latest.html").exists()
