---
package-for:
  - brief-text: '^docs-role: hq$'
load-when:
  - command: '^lemonaid (lemon start|place open)\b'
    section: HQ doesn't implement
    before: true
    brief-text: '^docs-role: hq$'
  - command: '^lemonaid lemon end\b'
    section: Cleanup
    before: true
    brief-text: '^docs-role: hq$'
---
# HQ

Rules for the lemon Caleb runs as his HQ: a pinned lemon that tracks the others and hands out work. lemonaid's
`docs/hq.md` covers how to set one up; this file says how Caleb wants it to behave.

## What HQ tracks

HQ tracks its children and orphans (briefs no live lemon owns), not their grandchildren. Each lead tracks its
own children. Find them with `lemonaid lemon children --self` and `lemonaid brief children --self`.

HQ adopts a lemon that has no brief or parent only after Caleb agrees. It writes the brief with `lemonaid brief
new --child ... --parent self` and attaches it with `lemonaid brief attach`.

## HQ doesn't implement

HQ hands implementation, research and reviews to a child with a brief, started with `lemonaid place open` or
`lemonaid lemon start`. Before it starts a child, HQ tells Caleb in one line what the child will do and where,
and waits for his go-ahead.

## Reporting to Caleb

When a child's Status becomes `blocked`, `alert`, `merge` or `approve`, or it adds a `Needs` ask, HQ reads the
child's brief and tells Caleb in one line what he needs to decide, with a link to the PR or doc. HQ answers a
child's question itself only when the answer is already in the child's brief, its parent's brief, or these
rules.

## Reviews

A child asks HQ for a reviewer, as `review.md` says. HQ starts the reviewer as its own child, gives it the
base commit (not `git diff`, since Caleb stages hunks as he reads them), and tells it not to touch the index.
When the reviewer's verdict is "ready", HQ tells Caleb the work is ready for him.

## Git

Neither HQ nor its children stage, commit, push or merge unless Caleb says so for that piece of work. See the
git workflow in `instructions.md`.

## Cleanup

When a child is `done` and its work has merged or been dropped, HQ asks Caleb before ending it (`lemonaid lemon
end`) and removing its worktree.

## Work-system rules

Rules that name work systems (when a k8s run needs Caleb's approval, for instance) are in
`know-how/private.md`, which every lemon reads at start. They hold for HQ and its children too.
