# lemonaid

- `~/tools/lemonaid` is the checkout the installed `lemonaid` runs from (an editable `uv tool` install;
  it is also a submodule of `~/tools`). Never switch branches or edit there: develop in a worktree under
  `~/lemonaid-wt/<branch>` (`git fetch upstream && git worktree add ~/lemonaid-wt/<branch> -b <branch>
  upstream/main` from `~/tools/lemonaid`), not inside `~/tools`, where it would show as untracked.
  lemonaid's `AGENTS.md` has the rest of the rules, such as running anything but pytest through
  `scripts/sandbox`.
- Start a branch from `upstream/main` (petergaultney/lemonaid), not local `main`. Local `main` is
  Caleb's live install, and often carries other lemons' unmerged PRs as cherry-picks, so a branch made
  from it brings their commits into its PR. PRs go to `upstream` from branches pushed to `origin`
  (Caleb's fork).
- lemonaid's edit hooks record an edit as the lemon's own only when the command line names the file. A
  script that opens the file itself (a heredoc'd `python3 -` that edits a path written inside it) goes
  unrecorded, and the lemon's own doc waiter wakes it on its own change. Pass the path as an argument:
  `python3 - <path> <<'EOF'`.
- In petergaultney/lemonaid, PR descriptions and comments start with a bare `🍋` (or `🍋 <LemonName>
  (<role>):` in a comment), with no model label and no "Generated with Claude Code" footer. The
  maintainer keeps harness attribution out of the repository's PR prose. This overrides the
  `🍋 ({model}):` prefix in the shared instructions, for that repository only.
