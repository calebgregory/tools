---
package-for:
  - cwd: '~/tools/lemonaid/**'
load-when:
  - edit: '~/tools/lemonaid/main/**'
    section: Worktrees and branches
    before: true
  - command: '^(wt co|git (checkout|switch) -[bc])\b'
    section: Worktrees and branches
    before: true
    cwd: '~/tools/lemonaid/**'
  - command: '^git push\b'
    section: Worktrees and branches
    before: true
    cwd: '~/tools/lemonaid/**'
  - command: '^python3? -( |$)'
    section: Edit hooks
    before: true
    cwd: '~/tools/lemonaid/**'
  - command: '^gh (pr|issue) (create|comment|review|edit)\b'
    section: PR prose in petergaultney/lemonaid
    before: true
    cwd: '~/tools/lemonaid/**'
---
# lemonaid

## Worktrees and branches

- `~/tools/lemonaid` is a wt (gent) clone of Caleb's fork: `.bare` holds the repository, and each
  worktree is a directory beside it. `~/tools/lemonaid/main` is the checkout the installed `lemonaid`
  runs from (an editable `uv tool` install). Never switch branches or edit there: develop in a
  worktree of your own, `~/tools/lemonaid/<branch>`, made by `lemonaid place open <branch>` with the
  root `~/tools/lemonaid`, or by hand with `git -C ~/tools/lemonaid/.bare fetch upstream && wt co
  <branch> upstream/main` from `~/tools/lemonaid`. Remove it with `wt rm <branch>` once its PR has
  merged. lemonaid's `AGENTS.md` has the rest of the rules, such as running anything but pytest
  through `scripts/sandbox`.
- Start a branch from `upstream/main` (petergaultney/lemonaid), not local `main`. Local `main` is
  Caleb's live install, and often carries other lemons' unmerged PRs as cherry-picks, so a branch made
  from it brings their commits into its PR. PRs go to `upstream` from branches pushed to `origin`
  (Caleb's fork), with `git push -u origin <branch>`: `wt co` sets a new branch to track
  `upstream/main`, so name the remote.

## Edit hooks

- lemonaid's edit hooks record an edit as the lemon's own only when the command line names the file. A
  script that opens the file itself (a heredoc'd `python3 -` that edits a path written inside it) goes
  unrecorded, and the lemon's own doc waiter wakes it on its own change. Pass the path as an argument:
  `python3 - <path> <<'EOF'`.

## PR prose in petergaultney/lemonaid

- In petergaultney/lemonaid, PR descriptions and comments start with a bare `🍋` (or `🍋 <LemonName>
  (<role>):` in a comment), with no model label and no "Generated with Claude Code" footer. The
  maintainer keeps harness attribution out of the repository's PR prose. This overrides the
  `🍋 ({model}):` prefix in the shared instructions, for that repository only.
