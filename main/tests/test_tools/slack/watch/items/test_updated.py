import datetime as dt

from tools.slack.watch import items

from .shared import ME, NOON, message, thread, verdict

_LATER = NOON + dt.timedelta(minutes=30)


def test_a_thread_that_needs_the_user_opens_an_item() -> None:
    question = message(NOON)

    found = items.updated(None, thread(question), verdict("speak_into", raised_by=question), _LATER, ME)

    assert found is not None
    assert (found.state, found.kind, found.author, found.raised_at, found.found_at) == (
        "open", "speak_into", "Ana", NOON, _LATER,
    )  # fmt: skip


def test_a_skipped_thread_opens_nothing() -> None:
    assert items.updated(None, thread(message(NOON)), verdict("skip"), _LATER, ME) is None


def test_an_item_keeps_when_it_was_found_as_the_thread_grows() -> None:
    question, more = message(NOON), message(_LATER)
    first = items.updated(None, thread(question), verdict("speak_into", raised_by=question), NOON, ME)

    again = items.updated(
        first, thread(question, more), verdict("speak_into", raised_by=question), _LATER, ME
    )

    assert again is not None
    assert (again.found_at, again.updated_at) == (NOON, _LATER)


def test_replying_hands_the_thread_to_the_brief() -> None:
    question = message(NOON)
    first = items.updated(None, thread(question), verdict("speak_into", raised_by=question), NOON, ME)

    after = items.updated(first, thread(question, message(_LATER, user_id=ME)), verdict("skip"), _LATER, ME)

    assert after is not None
    assert (after.state, after.reason) == ("handled", "you replied")


def test_a_mention_hands_the_thread_to_the_brief_without_claiming_a_reply() -> None:
    question = message(NOON)
    first = items.updated(None, thread(question), verdict("speak_into", raised_by=question), NOON, ME)

    mentioned = thread(question, message(_LATER, mentions=frozenset({ME})))
    after = items.updated(first, mentioned, verdict("skip"), _LATER, ME)

    assert after is not None
    assert (after.state, after.reason) == ("handled", "you were mentioned")


def test_a_question_asked_before_the_dismissal_was_processed_still_reopens() -> None:
    question, another = message(NOON), message(NOON + dt.timedelta(minutes=10))
    first = items.updated(None, thread(question), verdict("speak_into", raised_by=question), NOON, ME)
    assert first is not None
    checked_later = first._replace(state="dismissed", reason="checked off", updated_at=_LATER)

    after = items.updated(
        checked_later, thread(question, another), verdict("speak_into", raised_by=another), _LATER, ME
    )

    assert after is not None
    assert after.state == "open"


def test_a_question_someone_else_settles_is_marked_settled() -> None:
    question, answer = message(NOON), message(_LATER, user_id="BEN")
    first = items.updated(None, thread(question), verdict("speak_into", raised_by=question), NOON, ME)

    after = items.updated(first, thread(question, answer), verdict("know_about"), _LATER, ME)

    assert after is not None
    assert (after.state, after.reason) == ("handled", "settled")


def test_a_closed_item_opens_again_only_for_a_new_question() -> None:
    question, chatter, another = message(NOON), message(_LATER), message(_LATER + dt.timedelta(hours=1))
    first = items.updated(None, thread(question), verdict("speak_into", raised_by=question), NOON, ME)
    assert first is not None
    checked = first._replace(
        state="dismissed", reason="checked off", updated_at=NOON + dt.timedelta(minutes=5)
    )

    same_question = items.updated(
        checked, thread(question, chatter), verdict("speak_into", raised_by=question), _LATER, ME
    )
    new_question = items.updated(
        checked,
        thread(question, chatter, another),
        verdict("speak_into", raised_by=another),
        another.posted_at,
        ME,
    )

    assert same_question == checked
    assert new_question is not None
    assert (new_question.state, new_question.found_at) == ("open", another.posted_at)
