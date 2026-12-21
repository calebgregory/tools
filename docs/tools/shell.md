---
package: core
load-when:
  - command: '^env\b.*=~'
    section: Expand `~` yourself in an `env` argument
    before: true
---
# Shell

Quirks of Caleb's shell (zsh) and of shell expansion.

## Expand `~` yourself in an `env` argument

In `env PATH=~/bin:$PATH cmd`, the `PATH=...` is an argument to `env`, not a shell assignment, so the
shell leaves `~` as it is and `cmd` searches a directory literally named `~`. A lookup then falls
through to whatever is next on `PATH`, silently: a test meant to run a worktree's `lemonaid` ran the
installed one. Write `$HOME` instead of `~` there.

## zsh doesn't split an unquoted variable into words

Caleb's shell is zsh, and zsh doesn't split `$var` on spaces the way bash does. After
`tests="a.py b.py"`, `pytest $tests` passes one argument, `a.py b.py`, and pytest finds no
such file. Put the words in an array (`tests=(a.py b.py)`, then `pytest $tests`), or split
explicitly with `${=tests}`. A mutation check written this way runs no tests, and a grep
for `FAILED` over its output finds nothing, so it looks like the test passed without the
fix. Before trusting a check, see that the test actually ran: a pass count, or the test's
name in the output.

## Write a path out in full for a command that changes files

In `step && D=src/pkg; ruff format $D`, a failed `step` skips the assignment, and in a fresh shell `$D`
is then empty. `ruff format` with no path formats the whole current directory. On 2026-12-19 this
reformatted every file under `~/tools/main`, and six clean files had to be restored from HEAD. `ruff
check --fix` treats a missing path the same way. So give a command that changes files its full path, or
set the variable on its own line before anything can fail, and check it with `${D:?}`, which stops the
command when `D` is empty.
