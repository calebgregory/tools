---
load-when:
  - command: '^git commit\b.*--fixup'
    section: '`git commit --fixup` without paths commits the whole index'
    before: true
  - command: '^git push\b.*--force-with-lease'
    section: Give `--force-with-lease` a full SHA, and brace it in zsh
    before: true
---
# git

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
