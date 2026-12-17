import datetime as dt

import pytest

from tools.slack.threads import Message, Thread
from tools.slack.watch.judge import Kind, Verdict
from tools.slack.watch.replay import Alert, AlertPolicy, Judged, Run, Snapshot, choose_alerts
from tools.slack.watch.topics import Role

from .shared import ME, MONDAY, at, message, thread

_OPENING = Run(at("09:00"), at("00:00"), True)
_RUNS = [
    _OPENING,
    *(
        Run(at(f"{h:02}:{m:02}"), at(f"{h:02}:{m:02}") - dt.timedelta(minutes=15), False)
        for h, m in [(9, 15), (9, 30), (9, 45), (10, 0), (10, 15), (10, 30)]
    ),
]
_ROLES: dict[str, Role] = {"Boats": "owner", "Tooling": "contributor", "News": "following"}
_POLICY = AlertPolicy(min_score=75, max_per_day=5)


def _judged(
    run: Run,
    thread: Thread,
    *,
    kind: Kind = "speak_into",
    topic: str = "Boats",
    score: int = 90,
    raised_by: Message | None = None,
) -> Judged:
    opened_ts = (raised_by or thread.messages[0]).ts if kind == "speak_into" else ""
    return Judged(Snapshot(run, thread), Verdict(kind, topic, score, "why", opened_ts))


def test_alerts_at_the_next_run_when_it_still_needs_the_user() -> None:
    question = thread(message(at("09:05")))
    judged = _judged(_RUNS[1], question)

    alerts = choose_alerts([judged], _RUNS, {question.ref: question}, _ROLES, _POLICY, ME)

    assert alerts == [Alert(at("09:30"), judged)]


def test_a_contributor_topic_waits_an_hour() -> None:
    question = thread(message(at("09:05")))
    judged = _judged(_RUNS[1], question, topic="Tooling")

    alerts = choose_alerts([judged], _RUNS, {question.ref: question}, _ROLES, _POLICY, ME)

    assert alerts == [Alert(at("10:15"), judged)]


def test_no_alert_when_the_thread_is_settled_during_the_wait() -> None:
    question, answer = message(at("09:05")), message(at("09:20"), user_id="BEN")
    whole = thread(question, answer)
    judged = [_judged(_RUNS[1], thread(question)), _judged(_RUNS[2], whole, kind="know_about")]

    assert choose_alerts(judged, _RUNS, {whole.ref: whole}, _ROLES, _POLICY, ME) == []


def test_no_alert_when_the_user_replies_during_the_wait() -> None:
    question = message(at("09:05"))
    whole = thread(question, message(at("09:20"), user_id=ME))

    judged = _judged(_RUNS[1], thread(question))

    assert choose_alerts([judged], _RUNS, {whole.ref: whole}, _ROLES, _POLICY, ME) == []


@pytest.mark.parametrize(
    "run, topic, score",
    [(_OPENING, "Boats", 90), (_RUNS[1], "News", 90), (_RUNS[1], "none", 90), (_RUNS[1], "Boats", 74)],
    ids=["came in overnight", "following", "no topic", "low score"],
)
def test_left_for_the_brief(run: Run, topic: str, score: int) -> None:
    question = thread(message(run.at - dt.timedelta(minutes=5)))
    judged = _judged(run, question, topic=topic, score=score)

    assert choose_alerts([judged], _RUNS, {question.ref: question}, _ROLES, _POLICY, ME) == []


def test_the_highest_scores_take_the_days_last_places() -> None:
    questions = [thread(message(at("09:05") + dt.timedelta(seconds=n))) for n in range(3)]
    judged = [_judged(_RUNS[1], q, score=score) for q, score in zip(questions, (80, 99, 90), strict=True)]

    alerts = choose_alerts(
        judged, _RUNS, {q.ref: q for q in questions}, _ROLES, AlertPolicy(min_score=75, max_per_day=2), ME
    )

    assert [alert.judged.verdict.score for alert in alerts] == [99, 90]


def test_one_question_alerts_once_however_the_thread_goes_on() -> None:
    question, more = message(at("09:05")), message(at("09:50"))
    whole = thread(question, more)
    judged = [_judged(_RUNS[1], thread(question)), _judged(_RUNS[4], whole, raised_by=question)]

    alerts = choose_alerts(judged, _RUNS, {whole.ref: whole}, _ROLES, _POLICY, ME)

    assert alerts == [Alert(at("09:30"), judged[0])]


def test_a_new_question_in_the_thread_alerts_again() -> None:
    question, another = message(at("09:05")), message(at("09:50"))
    whole = thread(question, another)
    judged = [_judged(_RUNS[1], thread(question)), _judged(_RUNS[4], whole, raised_by=another)]

    alerts = choose_alerts(judged, _RUNS, {whole.ref: whole}, _ROLES, _POLICY, ME)

    assert alerts == [Alert(at("09:30"), judged[0]), Alert(at("10:15"), judged[1])]


def test_a_morning_reply_does_not_revive_an_overnight_question() -> None:
    question, clarification = message(at("08:55")), message(at("09:10"))
    whole = thread(question, clarification)
    judged = [_judged(_OPENING, thread(question)), _judged(_RUNS[1], whole, raised_by=question)]

    assert choose_alerts(judged, _RUNS, {whole.ref: whole}, _ROLES, _POLICY, ME) == []


def test_a_question_open_at_close_does_not_alert_the_next_day() -> None:
    tuesday = MONDAY + dt.timedelta(days=1)
    late = Run(at("18:00"), at("17:45"), False)
    next_day = [
        Run(at("09:00", day=tuesday), at("18:00"), True),
        Run(at("09:15", day=tuesday), at("09:00", day=tuesday), False),
        Run(at("09:30", day=tuesday), at("09:15", day=tuesday), False),
    ]
    question, nudge = message(at("17:50")), message(at("09:05", day=tuesday))
    whole = thread(question, nudge)
    judged = [_judged(late, thread(question)), _judged(next_day[1], whole, raised_by=question)]

    alerts = choose_alerts(judged, [_OPENING, late, *next_day], {whole.ref: whole}, _ROLES, _POLICY, ME)

    assert alerts == []


def test_a_different_question_during_the_wait_waits_its_own_turn() -> None:
    question, another = message(at("09:05")), message(at("09:29"))
    whole = thread(question, another)
    judged = [_judged(_RUNS[1], thread(question)), _judged(_RUNS[2], whole, raised_by=another)]

    alerts = choose_alerts(judged, _RUNS, {whole.ref: whole}, _ROLES, _POLICY, ME)

    assert alerts == [Alert(at("09:45"), judged[1])]


def test_the_same_question_keeps_the_time_it_has_waited() -> None:
    question, more = message(at("09:05")), message(at("09:20"))
    whole = thread(question, more)
    judged = [_judged(_RUNS[1], thread(question)), _judged(_RUNS[2], whole, raised_by=question)]

    alerts = choose_alerts(judged, _RUNS, {whole.ref: whole}, _ROLES, _POLICY, ME)

    assert alerts == [Alert(at("09:30"), judged[1])]
