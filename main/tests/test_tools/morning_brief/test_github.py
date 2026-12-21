import datetime as dt
import typing as ty

from tools.morning_brief import github

_TODAY = dt.date(2026, 12, 17)
_Node = dict[str, ty.Any]


def _review(number: int, *, reviewers: ty.Sequence[str] = ("me",), **overrides: ty.Any) -> _Node:
    return {
        "number": number, "title": f"review {number}", "url": f"https://github.com/r/pull/{number}",
        "isDraft": False, "additions": 1200, "deletions": 3, "createdAt": "2026-12-15T17:00:00Z", "headRefOid": "a1",
        "author": {"login": "ana"},
        "reviewRequests": {"nodes": [{"requestedReviewer": {"login": r} if r else {}} for r in reviewers]},
        **overrides,
    }  # fmt: skip


def _mine(number: int, *, checks: str = "SUCCESS", thread_authors: ty.Sequence[_Node] = (), **overrides: ty.Any) -> _Node:  # fmt: skip
    return {
        "number": number, "title": f"mine {number}", "url": f"https://github.com/r/pull/{number}",
        "isDraft": False, "reviewDecision": "REVIEW_REQUIRED", "mergeStateStatus": "BLOCKED",
        "updatedAt": "2026-12-15T17:00:00Z", "headRefOid": "a1",
        "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": checks}}}]},
        "reviewThreads": {
            "nodes": [{"isResolved": False, "comments": {"nodes": [{"id": f"c{n}", "author": a}]}} for n, a in enumerate(thread_authors)]
        },
        **overrides,
    }  # fmt: skip


def _post(login: str, body: str, created_at: str) -> _Node:
    return {"author": {"login": login}, "body": body, "createdAt": created_at}


def _issue(number: int, first: _Node, *comments: _Node) -> _Node:
    link = f"https://github.com/r/issues/{number}"
    return {
        "number": number,
        "title": f"issue {number}",
        "url": link,
        **first,
        "comments": {"nodes": comments},
    }


def _titles(*, reviews: ty.Sequence[_Node] = (), mine: ty.Sequence[_Node] = (), mentions: ty.Sequence[_Node] = ()) -> list[str]:  # fmt: skip
    data = {
        "viewer": {"login": "me"},
        "reviews": {"nodes": reviews}, "mine": {"nodes": mine}, "mentions": {"nodes": mentions},
    }  # fmt: skip
    return [item.title for item in github.rank(data, _TODAY)]


def test_ranks_reviews_then_replies_then_merges_then_repairs_then_mentions() -> None:
    titles = _titles(
        reviews=[_review(2), _review(1, createdAt="2026-12-10T17:00:00Z")],
        mine=[
            _mine(5, checks="FAILURE"),
            _mine(4, reviewDecision="APPROVED", mergeStateStatus="CLEAN"),
            _mine(3, reviewDecision="CHANGES_REQUESTED"),
        ],
        mentions=[_issue(6, _post("ana", "@me?", "2026-12-16T00:00:00Z"))],
    )

    assert titles == [
        "Review: review 1",
        "Review: review 2",
        "Revise: mine 3",
        "Merge: mine 4",
        "Fix: mine 5",
        "Reply: issue 6",
    ]


def test_leaves_out_drafts_and_reviews_asked_of_a_team() -> None:
    assert _titles(reviews=[_review(1, isDraft=True), _review(2, reviewers=[""])]) == []


def test_a_draft_of_mine_counts_only_when_a_person_waits_on_it() -> None:
    ana: _Node = {"login": "ana", "__typename": "User"}
    bot: _Node = {"login": "ci", "__typename": "Bot"}
    me: _Node = {"login": "me", "__typename": "User"}

    titles = _titles(
        mine=[
            _mine(1, isDraft=True, checks="FAILURE"),
            _mine(2, isDraft=True, thread_authors=[me, bot]),
            _mine(3, isDraft=True, thread_authors=[me, ana]),
        ]
    )

    assert titles == ["Answer: mine 3"]


def test_a_mention_goes_once_the_user_has_answered_it() -> None:
    asked = _post("ana", "@Me, can you look?", "2026-12-15T00:00:00Z")
    answered = _post("me", "done", "2026-12-16T00:00:00Z")
    asked_again = _post("ana", "@me and this?", "2026-12-17T00:00:00Z")

    assert _titles(mentions=[_issue(1, asked, answered)]) == []
    assert _titles(mentions=[_issue(1, asked, answered, asked_again)]) == ["Reply: issue 1"]


def test_a_pr_found_twice_is_listed_once() -> None:
    review = _review(1)
    mention = {**_issue(1, _post("ana", "@me", "2026-12-15T00:00:00Z")), "url": review["url"]}

    assert _titles(reviews=[review], mentions=[mention]) == ["Review: review 1"]


def test_an_approved_pr_is_ready_only_when_github_says_it_can_merge() -> None:
    no_checks = {"nodes": [{"commit": {"statusCheckRollup": None}}]}

    titles = _titles(
        mine=[
            _mine(1, reviewDecision="APPROVED", mergeStateStatus="BLOCKED"),
            _mine(2, reviewDecision="APPROVED", mergeStateStatus="BEHIND"),
            _mine(3, reviewDecision="APPROVED", mergeStateStatus="CLEAN", commits=no_checks),
            _mine(4, reviewDecision="APPROVED", mergeStateStatus="DIRTY"),
        ]
    )

    assert titles == ["Merge: mine 3", "Rebase: mine 4"]


def _versions(**data: ty.Sequence[_Node]) -> dict[str, str]:
    full = {
        "viewer": {"login": "me"},
        "reviews": {"nodes": []},
        "mine": {"nodes": []},
        "mentions": {"nodes": []},
    }
    for name, nodes in data.items():
        full[name] = {"nodes": nodes}
    return {item.key: item.version for item in github.rank(full, _TODAY)}


def test_a_push_or_a_new_reason_is_something_new_on_a_pr() -> None:
    failing = _versions(mine=[_mine(1, checks="FAILURE")])
    pushed = _versions(mine=[_mine(1, checks="FAILURE", headRefOid="b2")])
    approved = _versions(mine=[_mine(1, reviewDecision="APPROVED", mergeStateStatus="CLEAN")])
    same = _versions(mine=[_mine(1, checks="FAILURE", updatedAt="2026-12-16T09:00:00Z")])

    assert failing.keys() == pushed.keys() == approved.keys() == same.keys()
    assert failing != pushed and failing != approved and failing == same


def test_a_later_mention_is_something_new() -> None:
    first = _issue(1, _post("ana", "@me?", "2026-12-15T00:00:00Z"))
    again = _issue(
        1, _post("ana", "@me?", "2026-12-15T00:00:00Z"), _post("ana", "@me!", "2026-12-16T00:00:00Z")
    )

    assert _versions(mentions=[first]) != _versions(mentions=[again])


def _thread(comment_id: str, login: str = "ana") -> _Node:
    return {"isResolved": False, "comments": {"nodes": [{"id": comment_id, "author": {"login": login}}]}}


def test_a_new_reply_in_a_thread_that_already_waited_is_something_new() -> None:
    def waiting(*comment_ids: str) -> dict[str, str]:
        return _versions(mine=[{**_mine(1), "reviewThreads": {"nodes": [_thread(c) for c in comment_ids]}}])

    assert waiting("c1", "c2") != waiting("c1", "c3")
    assert waiting("c1", "c2") == waiting("c2", "c1")
