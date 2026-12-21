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
from tools.morning_brief import cli, github, headline, messages, model, mutes, page, schedule, server, todos
from tools.morning_brief.coverage import Coverage
from tools.morning_brief.model import Item, Section

from .shared import MADE_AT, brief, titles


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


def _saved(config: env.EnvTomlConfig, *items: Item) -> Path:
    pages_dir = config.morning_brief.pages_dir
    pages_dir.mkdir(exist_ok=True)
    (pages_dir / f"{MADE_AT:%Y-%m-%d}.json").write_text(
        model.to_json(brief(github=Section("GitHub", items)))
    )
    cli.morning_brief(redraw=True)  # publishes its page
    return pages_dir


def test_muting_checks_an_item_off_on_the_page_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(
        config,
        Item("Review A", "d", key="review:a", version="1"),
        Item("Fix B", "d", key="mine:b", version="1"),
        Item("Unknown", "d"),
    )

    cli.mute(2)
    with pytest.raises(argh.CommandError, match="can't be muted"):
        cli.mute(3)
    with pytest.raises(argh.CommandError, match="no item 9"):
        cli.mute(9)
    cli.muted()

    page_now = (pages_dir / "latest.html").read_text()
    assert titles(page_now, checked=True) == ["Fix B"]
    assert titles(page_now, checked=False) == ["Review A", "Unknown"]
    assert "1  Fix B  (since" in capsys.readouterr().out

    cli.unmute(1)

    assert titles((pages_dir / "latest.html").read_text(), checked=True) == []
    assert mutes.load(mutes.path(pages_dir)).by_key == {}


def test_the_next_brief_hides_what_was_checked_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, Item("Fix B", "d", key="mine:b", version="1"))
    cli.mute(1)
    unchanged = brief(
        made_at=dt.datetime.now().astimezone() + dt.timedelta(seconds=1),
        github=Section("GitHub", (Item("Fix B", "d", key="mine:b", version="1"),)),
    )
    monkeypatch.setattr(cli, "_gather", lambda *_: unchanged)

    cli.morning_brief()

    assert "Fix B" not in (pages_dir / "latest.html").read_text()


def test_a_new_brief_brings_back_what_has_moved_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, Item("Fix B", "d", key="mine:b", version="1"))
    cli.mute(1)
    moved_on = Item("Fix B", "d", key="mine:b", version="2")
    pushed = brief(made_at=dt.datetime.now().astimezone(), github=Section("GitHub", (moved_on,)))
    monkeypatch.setattr(cli, "_gather", lambda *_: pushed)

    cli.morning_brief()

    assert "Fix B" in (pages_dir / "latest.html").read_text()
    assert mutes.load(mutes.path(pages_dir)).by_key == {}


def test_nothing_is_muted_while_a_run_is_making_the_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    _saved(config, Item("Fix B", "d", key="mine:b", version="1"))

    with (
        cli._only_run(config.morning_brief.pages_dir),
        pytest.raises(argh.CommandError, match="another run"),
    ):
        cli.mute(1)


def test_a_number_names_the_item_on_the_page_whatever_the_settings_say_now(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path, items_per_category=2)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, *(Item(f"Item {n}", "d", key=f"k{n}", version="1") for n in (1, 2, 3)))
    config.morning_brief.items_per_category = 1  # edited after the page was drawn

    cli.mute(2)

    assert [each.title for each in mutes.load(mutes.path(pages_dir)).by_key.values()] == ["Item 2"]


def test_a_page_older_than_the_saved_brief_takes_no_numbers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, Item("Old", "d", key="old", version="1"))
    newer = brief(
        made_at=MADE_AT + dt.timedelta(hours=1), github=Section("GitHub", (Item("New", "d", key="new"),))
    )
    (pages_dir / f"{MADE_AT:%Y-%m-%d}.json").write_text(
        model.to_json(newer)
    )  # saved, then the drawing failed

    with pytest.raises(argh.CommandError, match="--redraw"):
        cli.mute(1)

    cli.morning_brief(redraw=True)
    cli.mute(1)

    assert list(mutes.load(mutes.path(pages_dir)).by_key) == ["new"]


def test_a_mute_that_cannot_be_drawn_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object, **__: object) -> str:
        raise ValueError("broken template")

    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, *(Item(f"Item {n}", "d", key=f"k{n}", version="1") for n in (1, 2)))

    with monkeypatch.context() as while_broken:
        while_broken.setattr(page, "render", broken)
        with pytest.raises(ValueError, match="broken"):
            cli.mute(1)
    after_failure = mutes.load(mutes.path(pages_dir))
    cli.mute(1)

    assert after_failure == mutes.NONE

    assert mutes.load(mutes.path(pages_dir)).by_key.keys() == {"k1"}
    assert titles((pages_dir / "latest.html").read_text(), checked=True) == ["Item 1"]


def test_a_page_left_behind_by_a_mute_is_drawn_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mutes were saved, and writing the page failed. The page's numbers still name the same items."""
    config = _config(tmp_path, scheduled=True)
    monkeypatch.setattr(env, "require_env", lambda: config)
    now = dt.datetime.now().astimezone()
    pages_dir = config.morning_brief.pages_dir
    pages_dir.mkdir()
    saved = brief(made_at=now, github=Section("GitHub", (Item("Item 1", "d", key="k1", version="1"),)))
    (pages_dir / f"{now:%Y-%m-%d}.json").write_text(model.to_json(saved))
    cli.morning_brief(redraw=True)
    real_draw = cli._draw

    def page_fails(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(cli, "_draw", page_fails)
    with pytest.raises(OSError):
        cli.mute(1)
    monkeypatch.setattr(cli, "_draw", real_draw)
    monkeypatch.setattr(schedule, "may_act", lambda *_, **__: True)
    monkeypatch.setattr(schedule, "needs_reading", lambda *_, **__: False)
    monkeypatch.setattr(schedule, "notify", lambda _message: None)

    cli.run_if_due()

    assert titles((pages_dir / "latest.html").read_text(), checked=True) == ["Item 1"]


def test_a_page_and_the_brief_it_shows_cannot_part(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Today's brief was saved, but its page was never drawn: yesterday's is still up. No number from it is
    taken for today's items, and the next scheduled start draws today's page."""
    config = _config(tmp_path, scheduled=True)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, Item("Yesterday's", "d", key="old", version="1"))
    now = dt.datetime.now().astimezone()
    today = brief(made_at=now, github=Section("GitHub", (Item("Today's", "d", key="new", version="1"),)))
    (pages_dir / f"{now:%Y-%m-%d}.json").write_text(model.to_json(today))

    with pytest.raises(argh.CommandError, match="--redraw"):
        cli.mute(1)
    monkeypatch.setattr(schedule, "may_act", lambda *_, **__: True)
    monkeypatch.setattr(schedule, "needs_reading", lambda *_, **__: False)
    monkeypatch.setattr(schedule, "notify", lambda _message: None)
    cli.run_if_due()
    cli.mute(1)

    assert titles((pages_dir / "latest.html").read_text(), checked=True) == ["Today's"]
    assert list(mutes.load(mutes.path(pages_dir)).by_key) == ["new"]


def test_a_retried_unmute_cannot_unmute_another(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, *(Item(f"Item {n}", "d", key=f"k{n}", version="1") for n in (1, 2)))
    cli.mute(1, 2)
    real_draw = cli._draw

    def page_fails(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(cli, "_draw", page_fails)
    with pytest.raises(OSError):
        cli.unmute(1)
    monkeypatch.setattr(cli, "_draw", real_draw)
    with pytest.raises(argh.CommandError, match="nothing is muted as 1"):
        cli.unmute(1)

    assert list(mutes.load(mutes.path(pages_dir)).by_key) == ["k2"]


def test_mute_hides_an_item_whose_old_mute_is_still_on_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The brief with the new version was drawn, but no run has dropped the old mute yet."""
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, Item("Fix B", "d", key="mine:b", version="1"))
    cli.mute(1)
    pushed = brief(
        made_at=MADE_AT + dt.timedelta(hours=1),
        github=Section("GitHub", (Item("Fix B", "d", key="mine:b", version="2"),)),
    )
    (pages_dir / f"{MADE_AT:%Y-%m-%d}.json").write_text(model.to_json(pushed))
    cli.morning_brief(redraw=True)

    cli.mute(1)

    assert titles((pages_dir / "latest.html").read_text(), checked=True) == ["Fix B"]


def test_checking_an_item_mutes_it_and_unchecking_unmutes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, Item("Fix B", "d", key="mine:b", version="1"))
    settings = config.morning_brief

    for _ in range(2):  # a check sent twice, as a retry would
        cli._set_checked(settings, made_at=MADE_AT, number=1, checked=True)
    checked_page = (pages_dir / "latest.html").read_text()
    muted = mutes.load(mutes.path(pages_dir))
    for _ in range(2):
        cli._set_checked(settings, made_at=MADE_AT, number=1, checked=False)

    assert titles(checked_page, checked=True) == ["Fix B"]
    assert [(each.key, each.number) for each in muted.by_key.values()] == [("mine:b", 1)]
    assert mutes.load(mutes.path(pages_dir)).by_key == {}
    assert titles((pages_dir / "latest.html").read_text(), checked=False) == ["Fix B"]


def test_a_check_from_an_older_page_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, Item("Fix B", "d", key="mine:b", version="1"))

    with pytest.raises(server.Refused, match="reload the page"):
        cli._set_checked(
            config.morning_brief, made_at=MADE_AT - dt.timedelta(days=1), number=1, checked=True
        )

    assert mutes.load(mutes.path(pages_dir)) == mutes.NONE


@pytest.mark.parametrize("number", [2, 9], ids=["an item without a key", "a number not on the page"])
def test_only_an_item_that_can_be_muted_can_be_checked(
    number: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    _saved(config, Item("Fix B", "d", key="mine:b", version="1"), Item("Unknown", "d"))

    with pytest.raises(server.Refused, match=f"item {number} can't be checked off"):
        cli._set_checked(config.morning_brief, made_at=MADE_AT, number=number, checked=True)


def test_nothing_is_checked_while_a_run_is_making_the_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    _saved(config, Item("Fix B", "d", key="mine:b", version="1"))

    with (
        cli._only_run(config.morning_brief.pages_dir),
        pytest.raises(server.Refused, match="another run"),
    ):
        cli._set_checked(config.morning_brief, made_at=MADE_AT, number=1, checked=True)


@pytest.mark.parametrize("checked", [True, False], ids=["a check", "an uncheck"])
def test_a_retry_draws_the_page_that_a_failed_write_left_behind(
    checked: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, Item("Fix B", "d", key="mine:b", version="1"))
    settings = config.morning_brief
    if not checked:
        cli._set_checked(settings, made_at=MADE_AT, number=1, checked=True)
    real_draw = cli._draw

    def page_fails(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(cli, "_draw", page_fails)
    with pytest.raises(OSError):
        cli._set_checked(settings, made_at=MADE_AT, number=1, checked=checked)
    monkeypatch.setattr(cli, "_draw", real_draw)
    cli._set_checked(settings, made_at=MADE_AT, number=1, checked=checked)

    assert titles((pages_dir / "latest.html").read_text(), checked=checked) == ["Fix B"]
    assert [each.number for each in mutes.load(mutes.path(pages_dir)).by_key.values()] == (
        [1] if checked else []
    )


def test_install_draws_the_last_page_with_checkboxes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, Item("Fix B", "d", key="mine:b", version="1"))
    latest = pages_dir / "latest.html"
    latest.write_text(latest.read_text().replace(server.TOKEN_SLOT, ""))  # drawn before checkboxes
    installed: list[str] = []
    monkeypatch.setattr(cli.launchd, "install", lambda agent: installed.append(agent.label))

    cli.install()

    assert installed == ["local.morning-brief", "local.morning-brief-server"]
    assert server.TOKEN_SLOT in latest.read_text()


def test_install_while_a_run_holds_the_page_says_how_to_add_checkboxes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A scheduled start that has nothing to do holds the lock too, so nothing may draw the page."""
    config = _config(tmp_path)
    monkeypatch.setattr(env, "require_env", lambda: config)
    pages_dir = _saved(config, Item("Fix B", "d", key="mine:b", version="1"))
    monkeypatch.setattr(cli.launchd, "install", lambda _agent: None)

    with cli._only_run(pages_dir):
        cli.install()

    assert "run `morning-brief --redraw`" in capsys.readouterr().out
