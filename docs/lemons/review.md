---
package: briefed
load-when:
  - command: '^lemonaid (lemon start|place open)\b.*review'
    section: A child lemon asks its parent for a reviewer
    before: true
    not: {brief-text: '^docs-role: hq$'}
  - command: '^lemonaid (lemon start|place open)\b.*review'
    section: Start a reviewer in Codex
    before: true
  - command: '^lemonaid (lemon start|place open)\b.*review'
    section: Point a reviewer at the base commit, not at `git diff`
    before: true
---
# Review

## A child lemon asks its parent for a reviewer

If your brief has a parent, don't start a reviewer yourself, not even a quick Codex pass. When your
work needs a review, ask your parent for one (`lemonaid tell --parent`), naming the base commit, what
changed and what needs the hardest check. The parent starts the reviewer, keeps it in its own tree of
children, and cleans it up, so the review is recorded where the project's other reviews are. A
reviewer you start yourself is invisible to your parent and outlives your work. This holds even when
your brief says the work needs a review: read that as "ask your parent for one".

## Start a reviewer in Codex

Start every reviewer in Codex (`lemonaid lemon start ... --preset codex`), so a model other than the
Claude author reads the work. Run `~/tools/lemons/codex/global/usage_left.py` first: it sends Codex a
one-word request, reports how much of each usage window is left and when it resets, and exits 1, with
the reason, when Codex can't take the review (credits depleted, a usage window or spend cap used up).
It warns when a window is nearly used up. Its `--quick` mode reads the last request's limits without
sending one, so don't use it for this check. Fall back to a Claude reviewer only when it exits 1, and
say so in the reviewer's brief and to Caleb. The fallback is for that one review; check again before
the next one.

## Send fixes back to the reviewer before handing the work over

When a reviewer (a person, or another agent you asked) finds problems and you fix them, send the fixes
back to the same reviewer before you tell the user the work is ready. A fix is new code that nobody has
reviewed yet, and the reviewer already knows what it asked for, so it is the cheapest check of whether
the fix holds. Repeat until the reviewer's verdict is "ready", and only then hand the work to the user,
with the reviewer's verdict.

## Point a reviewer at the base commit, not at `git diff`

Caleb stages hunks as he reads them, so a plain `git diff` shows only what he hasn't read yet, and a
reviewer given it misses the rest. When you ask for a review of uncommitted work, name the commit the
work starts from and ask for `git diff <base>` plus untracked files, and ask the reviewer not to touch
the index, which is his record of what he has read.

## Put a doc for Caleb beside your brief

A doc you write for Caleb to read or comment on (a proposal, a QA list, a review guide, a design
draft) goes in a folder beside your brief: `~/.lemons/brief/<brief-file-stem>/`. A parent that sets a
child's Output-Doc uses the child's brief folder. Keep such docs out of the work notes vault's marj
development folder, which is for marj development only; `~/tools/docs/private/notes.md` names it.
