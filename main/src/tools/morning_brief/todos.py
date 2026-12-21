"""What the user's own notes say is due, and how many lemons wait on them."""

import datetime as dt
import json
import re
import subprocess
import typing as ty
import urllib.parse
from pathlib import Path

from tools.morning_brief.model import Item

_OPEN: ty.Final = re.compile(r"^\s*[-*] \[[ /]\] (?P<text>.+)$")
_ANY: ty.Final = re.compile(r"^\s*[-*] \[.\] (?P<text>.+)$")
_HEADING: ty.Final = re.compile(r"^#+ (?P<text>.+)$")
_DUE: ty.Final = re.compile(r"\{due: *(?P<date>\d{4}-\d{2}-\d{2})\}")
_NOTE_NAME: ty.Final = re.compile(r"\d{4}-\d{2}-\d{2}")
_FOLLOW_UPS: ty.Final = "**Follow-ups:**"

_STALE_AFTER: ty.Final = dt.timedelta(days=30)
_COMING_UP: ty.Final = dt.timedelta(days=7)

_MIN_TITLE_WORDS: ty.Final = 4

_LEMON_WAITS: ty.Final = frozenset({"blocked", "alert", "merge", "approve"})
_STATUS: ty.Final = re.compile(r"^(?:- )?status:\s*(?P<status>\w+)", re.IGNORECASE | re.MULTILINE)


class Todo(ty.NamedTuple):
    text: str
    heading: str
    due: dt.date | None
    path: Path


def _plain(markdown: str) -> str:
    text = re.sub(r"\s*(?:— *)?\[[^\]]*\]\([^)]*\)\s*$", "", re.sub(r"\{[^}]*\}", "", markdown).strip())
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"\s+(?=[:;,.])", "", re.sub(r"[`*~]", "", text)).strip(" —:;,")


def _title(text: str) -> str:
    """The todo without the explanation that follows a colon, unless what comes first is only a label."""
    ask, colon, _ = text.partition(": ")
    title = ask if colon and len(ask.split()) >= _MIN_TITLE_WORDS else text
    return title[:1].upper() + title[1:]


def _due(text: str) -> dt.date | None:
    return dt.date.fromisoformat(found["date"]) if (found := _DUE.search(text)) else None


def open_todos(text: str, path: Path) -> list[Todo]:
    todos, heading = [], ""
    for line in text.splitlines():
        if found := _HEADING.match(line):
            heading = re.sub(r"^\d+\. ", "", _plain(found["text"]))
        elif found := _OPEN.match(line):
            todos.append(Todo(_plain(found["text"]), heading, _due(found["text"]), path))
    return todos


def follow_ups(text: str, path: Path) -> list[Todo]:
    """Open items under a daily note's follow-ups, without the ones nested below them."""
    _, _, after = text.partition(_FOLLOW_UPS)
    block = re.split(r"^(?:\*\*|#)", after, maxsplit=1, flags=re.MULTILINE)[0]
    return open_todos(re.sub(r"^[ \t]+.*$", "", block, flags=re.MULTILINE), path)


def _is_same(one: str, other: str) -> bool:
    """The same words, or the same ask with another explanation after its colon."""
    return " ".join(one.lower().split()) == " ".join(other.lower().split()) or (
        _title(one).lower() == _title(other).lower()
    )


def _due_phrase(due: dt.date, today: dt.date) -> str:
    n_days = (due - today).days
    if n_days < 0:
        return f"Was due {due:%A}" if n_days > -7 else f"Was due {due:%B %-d}"
    return "Due tomorrow" if n_days == 1 else f"Due {due:%A}"


def _note_link(path: Path, vault_root: Path | None) -> str:
    if vault_root is None or not path.is_relative_to(vault_root):
        return path.as_uri()
    note = path.relative_to(vault_root).with_suffix("")
    return f"obsidian://open?vault={urllib.parse.quote(vault_root.name)}&file={urllib.parse.quote(str(note), safe='')}"


def _item(todo: Todo, today: dt.date, vault_root: Path | None) -> Item:
    where = f"in your todo, under {todo.heading}" if todo.heading else "in your todo"
    if todo.due is None:
        detail = f"A follow-up from your {todo.path.stem} note."
    elif todo.due == today:
        detail = f"{where[:1].upper()}{where[1:]}."  # the page marks what is due today itself
    else:
        detail = f"{_due_phrase(todo.due, today)}, {where}."
    return Item(
        _title(todo.text),
        detail,
        _note_link(todo.path, vault_root),
        due_today=todo.due == today,
        key=f"todo:{todo.path}:{todo.heading}:{todo.text}",
        version=f"{todo.due or ''}",
    )


class Reminders(ty.NamedTuple):
    due: list[Item]
    """Due today, then up to 30 days ago; older ones only on the first workday of the week."""
    coming_up: list[Item]
    follow_ups: list[Item]


def remind(
    todo_text_by_path: dict[Path, str],
    daily_note: tuple[Path, str] | None,
    today: dt.date,
    *,
    is_first_workday: bool,
    vault_root: Path | None,
) -> Reminders:
    todos = [todo for path, text in todo_text_by_path.items() for todo in open_todos(text, path)]
    dated = sorted(((todo.due, todo) for todo in todos if todo.due), key=lambda pair: pair[0])
    due_today = [todo for date, todo in dated if date == today]
    overdue = [todo for date, todo in dated if date < today and today - date <= _STALE_AFTER]
    stale = [todo for date, todo in dated if today - date > _STALE_AFTER] if is_first_workday else []
    coming_up = [todo for date, todo in dated if today < date <= today + _COMING_UP]

    recorded = [
        _plain(found["text"])
        for text in todo_text_by_path.values()
        for line in text.splitlines()
        if (found := _ANY.match(line))
    ]
    new_follow_ups = [
        todo
        for todo in (follow_ups(daily_note[1], daily_note[0]) if daily_note else [])
        if not any(_is_same(todo.text, text) for text in recorded)
    ]

    def items(chosen: list[Todo]) -> list[Item]:
        return [_item(todo, today, vault_root) for todo in chosen]

    return Reminders(items([*due_today, *overdue, *stale]), items(coming_up), items(new_follow_ups))


def latest_daily_note(daily_notes_dir: Path, today: dt.date) -> Path | None:
    """The newest `YYYY/YYYY-MM-DD.md`, however old."""
    notes = [
        p
        for p in daily_notes_dir.glob("[0-9]*/*.md")
        if _NOTE_NAME.fullmatch(p.stem) and p.stem <= f"{today}"
    ]
    return max(notes, key=lambda p: p.stem, default=None)


def _waits(brief_text: str) -> bool:
    header = brief_text.partition("\n## ")[0]
    found = _STATUS.search(header)
    return found is not None and found["status"].lower() in _LEMON_WAITS


def lemons_waiting() -> Item | None:
    listed = subprocess.run(
        ["lemonaid", "brief", "list", "--json"], capture_output=True, text=True, check=True, timeout=30
    )
    live = [b for b in json.loads(listed.stdout) if not b["archived"]]
    n_waiting = sum(_waits(path.read_text()) for b in live if (path := Path(b["path"])).exists())
    if not n_waiting:
        return None
    lemons = "lemon is" if n_waiting == 1 else "lemons are"
    return Item(f"{n_waiting} {lemons} waiting on you", "Your lemonaid inbox has them.")
