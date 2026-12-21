import datetime as dt

from tools.slack.threads import Message, Thread, ThreadRef
from tools.slack.watch import report
from tools.slack.watch.backtest import Backtest, SearchCheck
from tools.slack.watch.judge import Verdict
from tools.slack.watch.replay import Judged, Run, Snapshot

_AT = dt.datetime(2026, 12, 7, 12, tzinfo=dt.UTC)


def _judged(root_ts: str, verdict: Verdict) -> Judged:
    thread = Thread(ThreadRef("C1", root_ts), "data", "link", (Message(root_ts, "U1", "Ana", "text"),))
    return Judged(Snapshot(Run(_AT, _AT, False), thread), verdict)


def test_a_lowered_verdict_is_listed_even_when_the_first_reader_gave_no_reason() -> None:
    lowered = _judged(
        "1000000001.000000", Verdict("know_about", "Boats", 50, "settled", "", lowered_why="")
    )
    plain = _judged("1000000002.000000", Verdict("know_about", "Boats", 50, "news", ""))
    backtest = Backtest(
        since=_AT,
        until=_AT,
        user_id="ME",
        n_channels=1,
        n_working_days=1,
        search_check=SearchCheck(0, 0),
        thread_by_ref={item.snapshot.thread.ref: item.snapshot.thread for item in (lowered, plain)},
        judged=[lowered, plain],
        alerts=[],
        joined=[],
        cost_usd=0.0,
    )

    assert report._lowered(backtest) == [lowered]
