---
load-when:
  - command: '^(git grep|sed)\b.*\\b'
    section: Check that a search can match before trusting an empty result
    before: true
  - command: '^grep\b'
    section: Don't trust an empty result from `grep` in Claude Code's shell
---
# Search tools

When a search tool's empty result can't be trusted.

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
