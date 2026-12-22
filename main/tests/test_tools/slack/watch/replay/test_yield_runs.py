import datetime as dt

import pytest

from tools.slack.watch.replay import Run, WorkingTime, yield_runs

from .shared import MONDAY, at

_MON_TO_THU = WorkingTime(frozenset({0, 1, 2, 3}), dt.time(9), dt.time(9, 15))


def test_the_first_run_of_a_day_covers_the_time_since_the_last_one() -> None:
    thursday, next_monday = MONDAY + dt.timedelta(days=3), MONDAY + dt.timedelta(days=7)

    runs = list(yield_runs(at("00:00", day=thursday), at("09:00", day=next_monday), _MON_TO_THU))

    assert runs == [
        Run(at("09:00", day=thursday), at("00:00", day=thursday), True),
        Run(at("09:15", day=thursday), at("09:00", day=thursday), False),
        Run(at("09:00", day=next_monday), at("09:15", day=thursday), True),
    ]


@pytest.mark.parametrize(
    "moment, expected",
    [
        (at("09:00"), True),
        (at("09:15"), True),
        (at("09:16"), False),
        (at("08:59"), False),
        (at("09:00", day=MONDAY + dt.timedelta(days=4)), False),
    ],
    ids=["opening", "closing", "after hours", "before hours", "friday"],
)
def test_working_time_includes(moment: dt.datetime, expected: bool) -> None:
    assert _MON_TO_THU.includes(moment) == expected
