import datetime as dt
from pathlib import Path

import argh
import pytest
from tools import env
from tools.morning_brief import cli, github, headline, messages, model, todos
from tools.morning_brief.coverage import Coverage

from .shared import MADE_AT, brief


def _config(tmp_path: Path) -> env.EnvTomlConfig:
    return env.EnvTomlConfig(morning_brief=env.MorningBriefConfig(pages_dir=tmp_path / "pages"))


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
    assert {source.failure for source in sources} == {"ConnectionError, see the log"}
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
    monkeypatch.setattr(env, "require_env", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "_gather", lambda *_: pytest.fail("read the sources"))

    with pytest.raises(argh.CommandError, match="slack-user-id"):
        cli.morning_brief()
