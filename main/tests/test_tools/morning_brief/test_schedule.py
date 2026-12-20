import datetime as dt
from pathlib import Path

import pytest
from tools.morning_brief import schedule

_ZONE = dt.timezone(dt.timedelta(hours=-5))
_NINE = dt.time(9)
_MONDAY_TO_THURSDAY = frozenset(range(4))


def _moment(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=_ZONE)


@pytest.mark.parametrize(
    ("now", "may_act"),
    [
        ("2026-12-17T09:00", True),
        ("2026-12-17T14:30", True),
        ("2026-12-17T08:45", False),
        ("2026-12-18T09:00", False),
    ],
    ids=["on time", "the Mac slept until the afternoon", "too early", "a day off"],
)
def test_the_agent_acts_only_on_workdays_from_the_set_time(now: str, may_act: bool) -> None:
    assert schedule.may_act(_moment(now), at=_NINE, workdays=_MONDAY_TO_THURSDAY) is may_act


@pytest.mark.parametrize(
    ("last_tried", "last_made", "needs_reading"),
    [
        ("2026-12-16", "2026-12-16T09:01", True),
        (None, None, True),
        ("2026-12-17", None, False),
        ("2026-12-16", "2026-12-17T09:05", False),
        ("2026-12-16", "2026-12-17T00:30", True),
    ],
    ids=["yesterday's", "never", "already tried", "made by hand since nine", "made by hand before nine"],
)
def test_everything_is_read_once_a_day(
    last_tried: str | None, last_made: str | None, needs_reading: bool
) -> None:
    result = schedule.needs_reading(
        _moment("2026-12-17T09:15"),
        at=_NINE,
        last_tried=dt.date.fromisoformat(last_tried) if last_tried else None,
        last_made=_moment(last_made) if last_made else None,
    )

    assert result is needs_reading


@pytest.mark.parametrize(
    ("text", "expected"), [("2026-12-17\n", dt.date(2026, 12, 17)), ("garbled", None), (None, None)]
)
def test_reads_when_it_last_tried(text: str | None, expected: dt.date | None, tmp_path: Path) -> None:
    path = tmp_path / "last-scheduled"
    if text is not None:
        path.write_text(text)

    assert schedule.read_last_tried(path) == expected
