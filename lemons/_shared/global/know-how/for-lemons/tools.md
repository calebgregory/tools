# Tools

Quirks of the tools a lemon works with, and how to check what they tell you.

## Check that a search can match before trusting an empty result

An empty search result proves nothing until you know the pattern can match. `git grep -E` uses POSIX
extended regular expressions, which have no `\b`, so a pattern containing it silently matches nothing and
a search for leftover names reports none. Spell the boundary out (`name([^a-z_]|$)`), or use `git grep -P`
where PCRE is available. Before relying on "no matches", run the pattern once against a line you know is
there.

The same holds for a replacement. macOS's BSD `sed` has no `\b` either, so `sed 's/\bNAME\b/_NAME/g'`
silently changes nothing. Do word-boundary replacements with Python's `re`, and grep for the new name
afterwards.

## Don't trust an empty result from `grep` in Claude Code's shell

In Claude Code's Bash tool, `grep` is a shell function from the session's shell snapshot,
not `/usr/bin/grep`, and it can return nothing where plain grep finds matches: a
`grep -rl` over the notes vault reported no files that refer to a name, while Python
found seven. When an empty search decides what you do next (whether anything refers to a
file you are moving, say), check it with `command grep` or a few lines of Python.

## Pass a string with a `\u` escape through a file, not a shell argument

A `﻿` written inside single quotes on a Bash tool command line reached the program as
the actual byte order mark character, so a search for the six characters `﻿` in a
source file matched nothing. Put such a string in a file or a quoted heredoc
(`<<'EOF'`) and have the program read it, then check the match count.

## Write escape sequences with a shell heredoc, not Claude Code's Write tool

Claude Code's Write tool turns `\uXXXX` escapes in the content it writes into the characters
themselves, so `"\u2028"` in Python source becomes a literal line separator and `` `\u003e` `` in a
doc becomes `` `>` ``. When a file must contain a backslash escape, write it with a quoted shell
heredoc (`cat > file <<'EOF'`), whose content reaches the file byte for byte, or build the character
in code (`chr(0x2028)`). Afterwards, check the file with `grep` for the escape you meant to write.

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

## End a headless nvim script on every path

`nvim --headless -u script.lua` runs the script and then waits for input. If the script raises before
its final `qa!`, nvim sits there until an outer timeout kills it, and the run looks like a hang with
no output. Run the script's body under `xpcall`, then write the results and quit whether or not it
succeeded. Write each check to a file as it runs too, so a run that does hang shows how far it got.

## Compare nvim buffer names, not the paths you opened

On macOS, `/tmp` is a symlink to `/private/tmp`, and nvim names a buffer by the resolved path. A
buffer opened as `/tmp/x/code.py` is named `/private/tmp/x/code.py`. Code that keys anything by a
buffer's name (`nvim_buf_get_name`) won't match the path a test built from `/tmp`. Take the name from
the buffer.

## Write a Slack draft for pasting in Markdown, not Slack's API markup

Slack's `<https://url|text>` links and `<@U123|name>` mentions render only in a message sent through the
API. Pasted into Slack's message editor, they show as literal text. So a draft that Caleb will paste
himself, or paste into an edit of an existing message, uses Markdown links (`[text](url)`, which the
editor renders) and plain `@name` mentions. Keep the API markup for messages you post with the Slack
tool. The Slack tool can post but not edit or delete a message, so updating a post in place is a paste
by Caleb.

## `git commit --fixup` without paths commits the whole index

`git commit --fixup=<commit>` with no paths commits everything staged, not just the change you meant to
fold. When Caleb has staged hunks as he read them, a fixup made this way sweeps his reviewed hunks into
it. Name the paths (`git commit --fixup=<commit> -- <paths>`), one fixup per target commit, and check
`git show --stat HEAD` before the rebase. If one went wrong, `git reset --soft HEAD~1` undoes it and
leaves the index as it was.

## Give `--force-with-lease` a full SHA, and brace it in zsh

A lease names the commit you expect the remote branch to be at:
`git push --force-with-lease=refs/heads/<branch>:<old> origin <new>:refs/heads/<branch>`. With a short SHA
for `<old>`, git refused the push twice: it compares the lease with the remote ref, which it can't do from
an abbreviation it has no object to expand against. Resolve both commits first (`O=$(git rev-parse
<short>)`) and pass the full SHAs.

In zsh, write the refspec as `"${N}:refs/heads/<branch>"`, not `"$N:refs/heads/..."`. zsh reads `:r` after
a parameter name as its "remove extension" modifier, so `$N:refs` becomes the SHA followed by `efs/...`,
and git reports `src refspec ... does not match any`. Braces end the parameter name before the colon.

## Check a script's CLI through its own entry point

argh builds a different command line depending on how you call it. `argh.dispatch_command(f)`, which a
script's `if __name__ == "__main__"` usually calls, makes a keyword-only parameter without a default a
positional argument; `ArghParser().set_default_command(f)` makes the same parameter an option (`--name`).
Two reviewers on 2026-12-04 checked a particular command through the bare parser, concluded the
documented positional form would fail, and were wrong. To check how a script parses, run its own
`--help`, or call the same function the script calls with your argv; don't rebuild the parser another
way.

