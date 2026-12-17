from tools.slack.watch.replay import Run, Snapshot, yield_snapshots

from .shared import ME, at, message, thread

_RUNS = [Run(at("09:15"), at("09:00"), False), Run(at("09:30"), at("09:15"), False)]


def test_a_thread_is_judged_as_it_stood_at_each_run_with_new_messages() -> None:
    question, answer = message(at("09:05")), message(at("09:20"), user_id="BEN")
    whole = thread(question, answer)

    snapshots = list(yield_snapshots([whole], _RUNS, ME))

    assert snapshots == [Snapshot(_RUNS[0], thread(question)), Snapshot(_RUNS[1], whole)]


def test_a_thread_is_left_to_the_brief_once_the_user_is_in_it_or_mentioned() -> None:
    joined = thread(message(at("09:05")), message(at("09:20"), user_id=ME))
    mentioned = thread(message(at("09:05"), mentions=frozenset({ME})))

    snapshots = list(yield_snapshots([joined, mentioned], _RUNS, ME))

    assert snapshots == [Snapshot(_RUNS[0], thread(joined.messages[0]))]
