from tools.slack.watch import items

from .shared import NOON, item, message, thread, verdict


def test_checked_ids_reads_only_checked_rows_that_end_in_an_id() -> None:
    note = (
        "- [x] Mon 12:00 [#data](https://x.slack.com/1) · Boats · why <!-- sw-0123456789ab -->\n"
        "- [ ] Mon 12:00 [#data](https://x.slack.com/2) · Boats · why <!-- sw-ba9876543210 -->\n"
        "- [x] Mon 12:00 [#data](https://x.slack.com/3) · Boats · no id\n"
    )

    assert items.checked_ids(note) == {"sw-0123456789ab"}


def test_a_checked_item_is_dismissed_and_others_stay_open() -> None:
    checked, unchecked = (
        item(link="https://x.slack.com/1"),
        item(link="https://x.slack.com/2", opened_ts="2"),
    )

    after = items.checked_off([checked, unchecked], {checked.id}, NOON)

    assert [(i.state, i.reason) for i in after] == [("dismissed", "checked off"), ("open", "")]


def test_a_checkmark_on_an_old_question_leaves_a_new_one_open() -> None:
    first_question = message(NOON)
    old = items.updated(
        None, thread(first_question), verdict("speak_into", raised_by=first_question), NOON, "ME"
    )
    another = message(NOON.replace(hour=13))
    new = items.updated(
        old,
        thread(first_question, another),
        verdict("speak_into", raised_by=another),
        another.posted_at,
        "ME",
    )
    assert old is not None and new is not None

    after = items.checked_off([new], {old.id}, another.posted_at)

    assert after[0].state == "open"
