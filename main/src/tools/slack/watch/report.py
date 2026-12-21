"""A backtest as Markdown for the user to mark right or wrong."""

import collections
import datetime as dt
import typing as ty

from tools.slack.threads import Thread, ThreadRef
from tools.slack.watch.backtest import Backtest
from tools.slack.watch.replay import Alert, Judged


_MIN_BRIEF_SCORE: ty.Final = 50


def _minutes(delta: dt.timedelta) -> str:
    minutes = round(delta.total_seconds() / 60)
    if minutes < 120:
        return f"{minutes} min"
    return f"{minutes / 60:.0f} h" if minutes < 48 * 60 else f"{minutes / 60 / 24:.0f} days"


def _what_happened_next(thread: Thread, after: dt.datetime, user_id: str) -> str:
    later = [message for message in thread.messages if message.posted_at > after and message.user_id]
    if not later:
        return "nobody replied in the thread after that"
    own = next((message for message in later if message.user_id == user_id), None)
    if own:
        return f"you replied {_minutes(own.posted_at - after)} later"
    return (
        f"others replied {_minutes(later[0].posted_at - after)} later, and you didn't reply in the thread"
    )


def _alert_line(alert: Alert, backtest: Backtest) -> str:
    thread, verdict = alert.judged.snapshot.thread, alert.judged.verdict
    outcome = _what_happened_next(backtest.thread_by_ref[thread.ref], alert.at, backtest.user_id)
    return (
        f"- [ ] {alert.at:%H:%M} [#{thread.channel_name}]({thread.link}) · {verdict.topic} · "
        f"{verdict.score}: {verdict.why} _({outcome})_"
    )


def _last_judged_by_ref(judged: ty.Iterable[Judged]) -> dict[ThreadRef, Judged]:
    return {item.snapshot.thread.ref: item for item in judged}


def _brief_items(backtest: Backtest) -> list[Judged]:
    """Those scoring `_MIN_BRIEF_SCORE` or more, and every open one."""
    alerted = {alert.judged.snapshot.thread.ref for alert in backtest.alerts}
    return [
        item
        for ref, item in _last_judged_by_ref(backtest.judged).items()
        if ref not in alerted
        and (
            item.verdict.kind == "speak_into"
            or (item.verdict.kind == "know_about" and item.verdict.score >= _MIN_BRIEF_SCORE)
        )
    ]


def _alerts_section(backtest: Backtest) -> list[str]:
    by_day: dict[dt.date, list[Alert]] = collections.defaultdict(list)
    for alert in backtest.alerts:
        by_day[alert.at.date()].append(alert)
    return [
        "## Alerts you would have got",
        "",
        "Check the ones you'd have wanted. Leave the rest, and say why in a comment if it isn't obvious.",
        *(
            line
            for day, alerts in sorted(by_day.items())
            for line in ("", f"### {day:%A %Y-%m-%d}", "", *(_alert_line(a, backtest) for a in alerts))
        ),
        *([] if by_day else ["", "None."]),
    ]


def _brief_section(backtest: Backtest) -> list[str]:
    by_topic: dict[str, list[Judged]] = collections.defaultdict(list)
    for item in _brief_items(backtest):
        by_topic[item.verdict.topic].append(item)
    return [
        "## Left for the morning brief",
        "",
        f"Each thread once, with its last verdict, when it scored {_MIN_BRIEF_SCORE} or more. **Open** marks one judged to need you that never alerted: "
        "it came in outside working hours, scored too low, or was settled too soon.",
        *(
            line
            for topic, items in sorted(by_topic.items())
            for line in (
                "",
                f"### {topic}",
                "",
                *(
                    f"- {item.snapshot.run.at:%m-%d} [#{item.snapshot.thread.channel_name}]"
                    f"({item.snapshot.thread.link}) · {item.verdict.score}: "
                    f"{'**Open.** ' if item.verdict.kind == 'speak_into' else ''}{item.verdict.why}"
                    for item in sorted(items, key=lambda item: item.verdict.score, reverse=True)
                ),
            )
        ),
    ]


def _lowered(backtest: Backtest) -> list[Judged]:
    """Each thread the second reader lowered and no reader's verdict later raised, as first lowered."""
    alerted = {alert.judged.snapshot.thread.ref for alert in backtest.alerts}
    first_by_ref: dict[ThreadRef, Judged] = {}
    for item in backtest.judged:
        ref = item.snapshot.thread.ref
        if item.verdict.lowered_why is not None and ref not in alerted:
            first_by_ref.setdefault(ref, item)
    return list(first_by_ref.values())


def _lowered_line(item: Judged, backtest: Backtest) -> str:
    run, thread, verdict = item.snapshot.run, item.snapshot.thread, item.verdict
    outcome = _what_happened_next(backtest.thread_by_ref[thread.ref], run.at, backtest.user_id)
    return (
        f"- [ ] {run.at:%m-%d %H:%M} [#{thread.channel_name}]({thread.link}) · {verdict.topic}: "
        f"{verdict.lowered_why} **Lowered to {_LABEL[verdict.kind]}:** {verdict.why} _({outcome})_"
    )


def _lowered_section(backtest: Backtest) -> list[str]:
    return [
        "## Raised by the first reader, held back by the second",
        "",
        "Check the ones you'd have wanted as an alert.",
        "",
        *(_lowered_line(item, backtest) for item in _lowered(backtest)),
    ]


_LABEL: ty.Final = {"speak_into": "speak into", "know_about": "know about", "skip": "skipped"}


def _joined_section(backtest: Backtest) -> list[str]:
    counts = collections.Counter(joined.verdict.kind for joined in backtest.joined)
    missed = [joined for joined in backtest.joined if joined.verdict.kind != "speak_into"]
    return [
        "## Threads you joined without being asked",
        "",
        f"You joined {len(backtest.joined)}. Judged as they stood just before your first reply: "
        f"{counts['speak_into']} speak into, {counts['know_about']} know about, {counts['skip']} skipped. "
        "The ones it didn't mark speak into:",
        "",
        *(
            f"- [ ] {joined.replied_at:%m-%d} [#{joined.thread.channel_name}]({joined.thread.link}) · "
            f"{_LABEL[joined.verdict.kind]}: {joined.verdict.why}"
            for joined in missed
        ),
        "",
        "Check the ones it should have raised. Many will be banter or congratulations.",
    ]


def render(backtest: Backtest) -> str:
    n_days = max(backtest.n_working_days, 1)
    return "\n".join(
        [
            "# Slack watcher backtest",
            "",
            f"{backtest.since:%Y-%m-%d %H:%M} to {backtest.until:%Y-%m-%d %H:%M}, {n_days} working days.",
            "",
            f"- **Alerts:** {len(backtest.alerts)}, about {len(backtest.alerts) / n_days:.1f} a working day.",
            f"- **Left for the brief:** {len(_brief_items(backtest))} threads.",
            f"- **Read:** {len(backtest.thread_by_ref)} threads in {backtest.n_channels} channels, judged "
            f"{len(backtest.judged)} times as they grew.",
            f"- **Second reader:** lowered the first reader's speak-into verdict on {len(_lowered(backtest))} "
            "threads that never alerted. They are listed below. Some might not have alerted anyway, for instance "
            "with too low a score; the report doesn't say which.",
            f"- **Search:** missed {backtest.search_check.n_missed} of the {backtest.search_check.n_read_directly} "
            "messages found by reading those channels and threads directly. A channel where search found nothing "
            "at all isn't checked.",
            "- **Not quite the past:** edited messages show their current text, and deleted ones are gone.",
            f"- **Cost:** ${backtest.cost_usd:.2f} at API prices, for the verdicts this run had to ask for.",
            "",
            *_alerts_section(backtest),
            "",
            *_lowered_section(backtest),
            "",
            *_joined_section(backtest),
            "",
            *_brief_section(backtest),
            "",
        ]
    )
