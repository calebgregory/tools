import datetime as dt
from pathlib import Path

import pytest
from tools.morning_brief import todos

_TODAY = dt.date(2026, 12, 17)
_TODO = Path("/notes/todo/todo.md")
_NOTE = Path("/notes/daily/2026/2026-12-15.md")


def _remind(todo: str, note: str = "", *, is_first_workday: bool = False) -> todos.Reminders:
    return todos.remind(
        {_TODO: todo},
        (_NOTE, note) if note else None,
        _TODAY,
        is_first_workday=is_first_workday,
        vault_root=Path("/notes"),
    )


def test_sorts_todos_by_when_they_are_due() -> None:
    reminders = _remind(
        """
## work
- [ ] late {due: 2026-12-10}
- [/] now {due: 2026-12-17} {status: started}
- [x] finished {due: 2026-12-17}
- [ ] soon {due: 2026-12-18}
- [ ] much later {due: 2026-12-30}
- [ ] someday
- [ ] vague {due: early 2027}
"""
    )

    assert [(i.title, i.detail, i.due_today) for i in reminders.due] == [
        ("Now", "In your todo, under work.", True),
        ("Late", "Was due December 10, in your todo, under work.", False),
    ]
    assert [(i.title, i.detail) for i in reminders.coming_up] == [
        ("Soon", "Due tomorrow, in your todo, under work.")
    ]


@pytest.mark.parametrize(("is_first_workday", "titles"), [(False, []), (True, ["Ancient"])])
def test_long_overdue_todos_show_once_a_week(is_first_workday: bool, titles: list[str]) -> None:
    reminders = _remind("- [ ] ancient {due: 2026-02-28}", is_first_workday=is_first_workday)

    assert [item.title for item in reminders.due] == titles


def test_a_title_drops_markup_links_and_the_explanation() -> None:
    text = "- [ ] water what the `back` garden needs: it may be *dry* {due: 2026-12-17} — [plan](./p.md)"

    [item] = _remind(text).due

    assert item.title == "Water what the back garden needs"
    assert item.link == "obsidian://open?vault=notes&file=todo%2Ftodo"


def test_a_label_before_a_colon_keeps_what_follows() -> None:
    [item] = _remind("- [ ] Ana: send her the plan {due: 2026-12-17}").due

    assert item.title == "Ana: send her the plan"


def test_follow_ups_leave_out_nested_items_and_what_the_todo_already_has() -> None:
    note = """
**Follow-ups:**

- [ ] build a Slack watcher: it watches channels and alerts me
  - [ ] seed its topics
- [ ] call the dentist about Tuesday
- [x] water the plants

**Notes:**

- [ ] not a follow-up
"""

    reminders = _remind("- [x] build a Slack watcher: alerts me on my topics", note)

    assert [(i.title, i.detail) for i in reminders.follow_ups] == [
        ("Call the dentist about Tuesday", "A follow-up from your 2026-12-15 note.")
    ]


def test_finds_the_newest_recent_note(tmp_path: Path) -> None:
    for name in (
        "2026/2026-11-24.md",
        "2026/2026-12-10.md",
        "2026/2026-12-15.md",
        "2026/2026-12-15.old.md",
    ):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.touch()

    assert todos.latest_daily_note(tmp_path, _TODAY) == tmp_path / "2026/2026-12-15.md"
    assert todos.latest_daily_note(tmp_path, dt.date(2026, 12, 14)) == tmp_path / "2026/2026-12-10.md"
    assert todos.latest_daily_note(tmp_path, dt.date(2026, 1, 1)) is None


@pytest.mark.parametrize(
    ("recorded", "shown"),
    [("Review the budget forecast", True), ("review  the budget `proposal`", False)],
    ids=["shares words", "same but for formatting"],
)
def test_a_follow_up_is_a_repeat_only_when_it_is_the_same_task(recorded: str, shown: bool) -> None:
    reminders = _remind(f"- [x] {recorded}", "**Follow-ups:**\n\n- [ ] Review the budget proposal\n")

    assert bool(reminders.follow_ups) is shown


@pytest.mark.parametrize(
    ("brief", "waits"),
    [
        ("---\nstatus: blocked\n---\n# T\n", True),
        ("# T\n\n- Status: merge\n\n## Now\n", True),
        ("---\nstatus: running\n---\n# T\n", False),
        ("# T\n\n## Now\n\nstatus: blocked\n", False),
    ],
    ids=["frontmatter", "older layout", "not waiting on the user", "only in the body"],
)
def test_reads_whether_a_lemon_waits_from_its_brief_header(brief: str, waits: bool) -> None:
    assert todos._waits(brief) is waits


def test_the_same_todo_under_two_headings_is_two_items() -> None:
    reminders = _remind("## a\n- [ ] call Ana {due: 2026-12-17}\n## b\n- [ ] call Ana {due: 2026-12-17}\n")

    first, second = reminders.due

    assert first.key != second.key
