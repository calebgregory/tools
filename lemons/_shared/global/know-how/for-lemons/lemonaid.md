# lemonaid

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
- lemonaid's edit hooks record an edit as the lemon's own only when the command line names the file. A
  script that opens the file itself (a heredoc'd `python3 -` that edits a path written inside it) goes
  unrecorded, and the lemon's own doc waiter wakes it on its own change. Pass the path as an argument:
  `python3 - <path> <<'EOF'`.
- In petergaultney/lemonaid, PR descriptions and comments start with a bare `🍋` (or `🍋 <LemonName>
  (<role>):` in a comment), with no model label and no "Generated with Claude Code" footer. The
  maintainer keeps harness attribution out of the repository's PR prose. This overrides the
  `🍋 ({model}):` prefix in the shared instructions, for that repository only.

## Set your emoji as soon as you have a brief

When a brief is attached to you, whether you started with it or it was attached later, set your
inbox emoji before you go on with the work. Caleb uses the emoji to tell lemons apart in the inbox
and on tmux tabs.

- A reviewer, a lemon whose brief asks it to review another lemon's work, uses 🧐:
  `lemonaid inbox emoji --self 🧐`.
- Any other lemon picks an emoji that suits its work and that no live session holds
  (`lemonaid inbox emojis` lists the taken ones). Pick it yourself; don't ask Caleb.

lemonaid refuses an emoji that another live session holds, so a second reviewer running at the same
time can't take 🧐. Use 🔍 then, or 🔎 if that is taken too.
