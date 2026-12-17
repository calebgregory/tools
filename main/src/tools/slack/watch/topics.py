"""The note that says what the user knows about. Claude reads it whole; we read only names and roles."""

import re
import typing as ty
from pathlib import Path

Role = ty.Literal["owner", "active", "contributor", "following"]
_ROLES: ty.Final = frozenset(ty.get_args(Role))
_HEADING: ty.Final = re.compile(r"^## (.+?)\s*$", re.MULTILINE)
_ROLE_LINE: ty.Final = re.compile(r"^role:\s*(\w+)\s*$", re.MULTILINE)
_SUGGESTIONS_HEADING: ty.Final = "Suggestions"


class TopicsNote(ty.NamedTuple):
    text: str
    """What Claude is given: everything above `## Suggestions`."""
    role_by_topic: dict[str, Role]


def parse(text: str) -> TopicsNote:
    in_force = re.split(rf"^## {_SUGGESTIONS_HEADING}\s*$", text, maxsplit=1, flags=re.MULTILINE)[0]
    _, *names_and_bodies = _HEADING.split(in_force)
    role_by_topic = {
        name: _role(name, body)
        for name, body in zip(names_and_bodies[::2], names_and_bodies[1::2], strict=True)
    }
    if not role_by_topic:
        raise ValueError("the topics note has no `## <topic>` headings")
    return TopicsNote(in_force.strip(), role_by_topic)


def _role(topic: str, body: str) -> Role:
    found = _ROLE_LINE.search(body)
    if found is None or found[1] not in _ROLES:
        raise ValueError(f"topic {topic!r} needs a line `role: <{' | '.join(sorted(_ROLES))}>`")
    return ty.cast(Role, found[1])


def load(path: Path) -> TopicsNote:
    return parse(path.read_text())
