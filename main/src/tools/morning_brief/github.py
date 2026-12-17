"""Reviews the user owes and what their own PRs need, from one GitHub search.

GitHub's notifications aren't used: a repo subscription buries the few that matter.
"""

import datetime as dt
import json
import subprocess
import textwrap
import typing as ty

from tools.morning_brief.model import Item

_OWN_PR_ACTIVE_WITHIN: ty.Final = dt.timedelta(days=30)
_TIMEOUT_SECONDS: ty.Final = 60
_QUERY: ty.Final = textwrap.dedent(
    """
    query($reviews: String!, $mine: String!, $mentions: String!) {
      viewer { login }
      reviews: search(type: ISSUE, first: 50, query: $reviews) { nodes { ... on PullRequest {
        number title url isDraft additions deletions createdAt author { login }
        reviewRequests(first: 50) { nodes { requestedReviewer { ... on User { login } } } }
      } } }
      mine: search(type: ISSUE, first: 50, query: $mine) { nodes { ... on PullRequest {
        number title url isDraft reviewDecision mergeStateStatus updatedAt
        commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
        reviewThreads(first: 100) { nodes {
          isResolved comments(last: 1) { nodes { author { __typename login } } }
        } }
      } } }
      mentions: search(type: ISSUE, first: 30, query: $mentions) { nodes {
        __typename
        ... on PullRequest { number title url createdAt body author { login }
          comments(last: 50) { nodes { author { login } body createdAt } } }
        ... on Issue { number title url createdAt body author { login }
          comments(last: 50) { nodes { author { login } body createdAt } } }
      } }
    }
    """
)

_Node = dict[str, ty.Any]


class _Ranked(ty.NamedTuple):
    tier: int
    since: str
    """Orders items within a tier, oldest first."""
    item: Item


def _login(node: _Node) -> str:
    return (node.get("author") or {}).get("login", "ghost")  # GitHub's name for a deleted account


def _days_ago(timestamp: str, today: dt.date) -> str:
    n_days = (today - dt.datetime.fromisoformat(timestamp).astimezone().date()).days
    return {0: "today", 1: "yesterday"}.get(n_days, f"{n_days} days ago")


def _review_owed(pr: _Node, me: str, today: dt.date) -> _Ranked | None:
    is_asked_by_name = any(
        (request["requestedReviewer"] or {}).get("login") == me for request in pr["reviewRequests"]["nodes"]
    )
    if pr["isDraft"] or not is_asked_by_name:
        return None
    size = f"+{pr['additions']:,} −{pr['deletions']:,}"
    opened = _days_ago(pr["createdAt"], today)
    detail = f"{_login(pr)} asked you by name on #{pr['number']}, opened {opened}. {size}."
    return _Ranked(1, pr["createdAt"], Item(f"Review: {pr['title']}", detail, pr["url"]))


def _n_threads_waiting_on_me(pr: _Node, me: str) -> int:
    last_authors = [
        thread["comments"]["nodes"][0]["author"] or {}
        for thread in pr["reviewThreads"]["nodes"]
        if not thread["isResolved"] and thread["comments"]["nodes"]
    ]
    return sum(author.get("login") != me and author.get("__typename") != "Bot" for author in last_authors)


def _own_pr_needs(pr: _Node, me: str) -> _Ranked | None:
    """Only a reviewer's words count on a draft: its checks and conflicts are expected to be unfinished."""
    rollup = pr["commits"]["nodes"][0]["commit"]["statusCheckRollup"] if pr["commits"]["nodes"] else None
    check_state = rollup["state"] if rollup else None
    n_waiting = _n_threads_waiting_on_me(pr, me)
    is_ready = pr["reviewDecision"] == "APPROVED" and pr["mergeStateStatus"] in ("CLEAN", "HAS_HOOKS")
    failing, conflicted = check_state in ("FAILURE", "ERROR"), pr["mergeStateStatus"] == "DIRTY"

    if pr["reviewDecision"] == "CHANGES_REQUESTED":
        tier, verb, detail = 2, "Revise", "A reviewer asked for changes"
    elif n_waiting:
        comments = "comment is" if n_waiting == 1 else "comments are"
        tier, verb, detail = 2, "Answer", f"{n_waiting} review {comments} waiting for your reply"
    elif pr["isDraft"]:
        return None
    elif is_ready:
        tier, verb, detail = 3, "Merge", "It's approved and ready to merge"
    elif failing:
        tier, verb, detail = 4, "Fix", "A check is failing"
    elif conflicted:
        tier, verb, detail = 4, "Rebase", "It conflicts with its base branch"
    else:
        return None
    return _Ranked(
        tier, pr["updatedAt"], Item(f"{verb}: {pr['title']}", f"{detail} on #{pr['number']}.", pr["url"])
    )


def _unanswered_mention(node: _Node, me: str, today: dt.date) -> _Ranked | None:
    posts = [node, *node["comments"]["nodes"]]
    mentions = [
        post for post in posts if f"@{me}".lower() in (post["body"] or "").lower() and _login(post) != me
    ]
    if not mentions:
        return None
    latest = max(mentions, key=lambda post: post["createdAt"])
    if any(_login(post) == me and post["createdAt"] > latest["createdAt"] for post in posts):
        return None
    detail = f"{_login(latest)} mentioned you on #{node['number']} {_days_ago(latest['createdAt'], today)}."
    return _Ranked(5, latest["createdAt"], Item(f"Reply: {node['title']}", detail, node["url"]))


def rank(data: dict[str, ty.Any], today: dt.date) -> list[Item]:
    me = data["viewer"]["login"]
    found = [
        *(_review_owed(pr, me, today) for pr in data["reviews"]["nodes"]),
        *(_own_pr_needs(pr, me) for pr in data["mine"]["nodes"]),
        *(_unanswered_mention(node, me, today) for node in data["mentions"]["nodes"]),
    ]
    ranked = sorted((r for r in found if r is not None), key=lambda r: (r.tier, r.since))
    first_by_url: dict[str, Item] = {}
    for r in ranked:
        first_by_url.setdefault(r.item.link, r.item)
    return list(first_by_url.values())


def gather(today: dt.date, *, look_back_days: int) -> list[Item]:
    queries = {
        "reviews": "is:pr is:open review-requested:@me archived:false",
        "mine": f"is:pr is:open author:@me archived:false updated:>={today - _OWN_PR_ACTIVE_WITHIN}",
        "mentions": f"is:open mentions:@me archived:false updated:>={today - dt.timedelta(look_back_days)}",
    }
    answer = subprocess.run(
        ["gh", "api", "graphql", "-f", f"query={_QUERY}"]
        + [arg for name, query in queries.items() for arg in ("-f", f"{name}={query}")],
        check=False,  # the error below says why, without the query
        capture_output=True,
        text=True,
        timeout=_TIMEOUT_SECONDS,
    )
    if answer.returncode:
        raise RuntimeError(f"gh: {answer.stderr.strip()[:200]}")
    return rank(json.loads(answer.stdout)["data"], today)
