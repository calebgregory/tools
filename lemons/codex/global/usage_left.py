#!/usr/bin/env python3
"""Report how much Codex usage is left. Exit 0 if Codex can take a review now, 1 if not, with the reason on stderr.

By default it sends Codex a one-word request, since only a live request shows the account's limits as they
are now, and reads the limits that request reported from its session log. `--quick` sends nothing and reads
the newest reading in Codex's session logs instead, which is as old as the last Codex request on this machine.

Codex writes a `rate_limits` snapshot per limit (`limit_id`) after each response. When the `codex` limit's
window runs out, the backend reports another limit (`premium`) with `rate_limit_reached_type` set, so we read
every limit from the last turn of a session, and refuse if any of them says Codex will refuse work. The
fields' types are `RateLimitSnapshot` in openai/codex's `codex-rs/protocol/src/protocol.rs`.
"""

import argparse
import glob
import json
import os
import subprocess
import sys
import tempfile
import time
import typing as ty
from datetime import datetime

_SESSIONS_GLOB: ty.Final = os.path.expanduser("~/.codex/sessions/*/*/*/rollout-*.jsonl")
_PROBE_TIMEOUT_SECONDS: ty.Final = 120
_NEARLY_USED_PERCENT: ty.Final = 90.0
_NEWEST_SESSIONS_TO_SEARCH: ty.Final = 20
_WINDOW_NAMES: ty.Final = {300: "5-hour", 10080: "weekly"}


class _Snapshot(ty.NamedTuple):
    taken_at: float
    rate_limits: dict[str, ty.Any]


class _Report(ty.NamedTuple):
    lines: list[str]
    refusals: list[str]
    nearly_used: list[str]


def _epoch_of(timestamp: str) -> float:
    return datetime.fromisoformat(timestamp).timestamp()


def _last_turn_snapshots(session_lines: ty.Iterable[str]) -> dict[str, _Snapshot]:
    """The newest snapshot of each limit reported in the session's last turn that reported any.

    A turn starts at `task_started`; a turn that reports no limits (one still running, say) doesn't hide the
    turn before it. We skip a line that isn't whole JSON, such as a record Codex is still writing.
    """
    last_reporting_turn: dict[str, _Snapshot] = {}
    current_turn: dict[str, _Snapshot] = {}
    for line in session_lines:
        if '"task_started"' not in line and '"rate_limits"' not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = record.get("payload")
        if not isinstance(payload, dict):
            continue
        if payload.get("type") == "task_started":
            current_turn = {}
        rate_limits = payload.get("rate_limits")
        if isinstance(rate_limits, dict):
            limit_id = rate_limits.get("limit_id") or "codex"
            current_turn[limit_id] = _Snapshot(_epoch_of(record["timestamp"]), rate_limits)
            last_reporting_turn = current_turn
    return last_reporting_turn


def _duration(seconds: float) -> str:
    minutes = max(0, round(seconds / 60))
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _local_time(epoch: float, now: float) -> str:
    moment = datetime.fromtimestamp(epoch).astimezone()
    clock = moment.strftime("%-I:%M%p").lower()
    same_day = moment.date() == datetime.fromtimestamp(now).astimezone().date()
    return clock if same_day else f"{moment:%a %b %-d} {clock}"


def _reset_phrase(resets_at: float, now: float) -> str:
    if resets_at <= now:
        return f"reset at {_local_time(resets_at, now)}, after this reading"
    return f"resets {_local_time(resets_at, now)} (in {_duration(resets_at - now)})"


def _usd(amount: str | None) -> str:
    return "unlimited" if amount == "unlimited" else f"${amount}"


def _credits(amount: str | None) -> str:
    return "unlimited" if amount == "unlimited" else f"{amount} credits"


def _describe(limit_id_onto_snapshot: dict[str, _Snapshot], now: float) -> _Report:
    lines: list[str] = []
    refusals: list[str] = []
    nearly_used: list[str] = []
    for limit_id, snapshot in limit_id_onto_snapshot.items():
        rate_limits = snapshot.rate_limits
        credits = rate_limits.get("credits") or {}
        can_spend_credits = bool(credits.get("unlimited")) or bool(credits.get("has_credits"))
        plan = f", {rate_limits['plan_type']} plan" if rate_limits.get("plan_type") else ""
        lines.append(f"{limit_id} limit{plan}:")

        for window_key in ("primary", "secondary"):
            window = rate_limits.get(window_key)
            if not window:
                continue
            minutes = window.get("window_minutes")
            name = _WINDOW_NAMES.get(minutes, f"{minutes}-minute" if minutes else window_key)
            used = window.get("used_percent")
            resets_at = window.get("resets_at")
            reset_since_reading = resets_at is not None and resets_at <= now
            lines.append(
                f"  {name}: "
                + (f"{used:.0f}% used" if used is not None else "use not reported")
                + (f", {_reset_phrase(resets_at, now)}" if resets_at is not None else "")
            )
            if used is None or reset_since_reading:
                continue
            if used >= 100 and not can_spend_credits:
                refusals.append(f"{limit_id} {name} window used up")
            elif used >= 100:
                nearly_used.append(f"{limit_id} {name} (spending credits)")
            elif used >= _NEARLY_USED_PERCENT:
                nearly_used.append(f"{limit_id} {name}")

        if credits.get("unlimited"):
            lines.append("  credits: unlimited")
        elif credits.get("has_credits"):
            lines.append(f"  credits: {credits.get('balance') or 'balance not reported'}")

        individual_limit = rate_limits.get("individual_limit")
        if individual_limit:
            amount = _usd if individual_limit.get("unit") == "usd" else _credits
            remaining = individual_limit.get("remaining_percent")
            cap_reset_since_reading = (individual_limit.get("resets_at") or now + 1) <= now
            cap_is_unlimited = individual_limit.get("limit") == "unlimited"
            lines.append(
                f"  your spend cap: {amount(individual_limit.get('used'))} of {amount(individual_limit.get('limit'))} used"
                + (f", {remaining}% left" if remaining is not None and not cap_is_unlimited else "")
                + (
                    f", {_reset_phrase(individual_limit['resets_at'], now)}"
                    if individual_limit.get("resets_at")
                    else ""
                )
            )
            if (
                remaining is not None
                and not cap_is_unlimited
                and not cap_reset_since_reading
                and remaining <= 0
            ):
                refusals.append(f"{limit_id} spend cap used up")

        if rate_limits.get("spend_control_reached") is True:
            lines.append("  spend control reached")
            refusals.append(f"{limit_id} spend control reached")
        if rate_limits.get("rate_limit_reached_type"):
            lines.append(f"  limit reached: {rate_limits['rate_limit_reached_type']}")
            refusals.append(f"{limit_id} {rate_limits['rate_limit_reached_type']}")
    return _Report(lines, refusals, nearly_used)


def _probe() -> tuple[str | None, str]:
    """Send Codex a one-word request. Returns (thread id, "") if it answered, else (None, the reason)."""
    with tempfile.TemporaryDirectory() as scratch:
        try:
            probe = subprocess.run(
                [
                    "codex",
                    "exec",
                    "--skip-git-repo-check",
                    "--json",
                    "-s",
                    "read-only",
                    "Reply with the single word ok.",
                ],
                cwd=scratch,
                stdin=subprocess.DEVNULL,
                check=False,
                capture_output=True,
                text=True,
                timeout=_PROBE_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            return None, f"no answer in {_PROBE_TIMEOUT_SECONDS}s"
    events = [json.loads(line) for line in probe.stdout.splitlines() if line.startswith("{")]
    answered = any(e.get("item", {}).get("type") == "agent_message" for e in events)
    if probe.returncode != 0 or not answered:
        errors = [
            json.dumps(e) for e in events if "error" in e.get("type", "") or e.get("type") == "turn.failed"
        ]
        return None, "\n  ".join(["", *(errors or probe.stderr.strip().splitlines()[-5:])])
    thread_id = next((e["thread_id"] for e in events if e.get("type") == "thread.started"), None)
    return thread_id, "" if thread_id else "it answered, but named no thread"


def _session_of(thread_id: str) -> str | None:
    return next(iter(glob.glob(_SESSIONS_GLOB.replace("rollout-*", f"rollout-*{thread_id}"))), None)


def _newest_reading() -> dict[str, _Snapshot]:
    newest_sessions = sorted(glob.glob(_SESSIONS_GLOB), key=os.path.getmtime, reverse=True)
    readings = []
    for path in newest_sessions[:_NEWEST_SESSIONS_TO_SEARCH]:
        with open(path) as session:
            snapshots = _last_turn_snapshots(session)
        if snapshots:
            readings.append(snapshots)
    return max(readings, key=lambda s: max(snapshot.taken_at for snapshot in s.values()), default={})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--quick",
        action="store_true",
        help="send Codex nothing; read the newest limits in its session logs, as old as its last request",
    )
    args = parser.parse_args()

    if args.quick:
        limit_id_onto_snapshot = _newest_reading()
        if not limit_id_onto_snapshot:
            print(
                "codex usage unknown: no rate limits in the newest Codex session logs; run without --quick",
                file=sys.stderr,
            )
            return 1
        source = "last reading"
    else:
        thread_id, failure = _probe()
        if thread_id is None:
            print(f"codex unavailable: {failure}", file=sys.stderr)
            return 1
        session = _session_of(thread_id)
        if session is None:
            print("codex available (its session log was not found, so no limits to report)")
            return 0
        with open(session) as lines:
            limit_id_onto_snapshot = _last_turn_snapshots(lines)
        if not limit_id_onto_snapshot:
            print("codex available (its session log reported no rate limits)")
            return 0
        source = "probe"

    now = time.time()
    taken_at = max(snapshot.taken_at for snapshot in limit_id_onto_snapshot.values())
    report = _describe(limit_id_onto_snapshot, now)
    age = "just now" if now - taken_at < 60 else f"{_duration(now - taken_at)} ago"
    when = f"{source} at {_local_time(taken_at, now)}, {age}"
    details = "\n".join(f"  {line}" for line in report.lines)
    if report.refusals:
        print(f"codex unavailable: {'; '.join(report.refusals)} ({when})\n{details}", file=sys.stderr)
        return 1
    nearly_used = f"; nearly used up: {', '.join(report.nearly_used)}" if report.nearly_used else ""
    print(f"codex available ({when}){nearly_used}\n{details}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
