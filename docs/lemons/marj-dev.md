---
package: marj-dev
load-when:
  - edit: '~/tools/marj/main/**'
    section: Worktrees and branches
    before: true
  - command: '^(wt co|git (checkout|switch) -[bc])\b'
    section: Worktrees and branches
    before: true
    cwd: '~/tools/marj/**'
  - edit: '**/src/marj/**/*.lua'
    section: 'A selection''s range: check it against a yank'
  - edit: '**/tests/marj/**/*.lua'
    section: Compare nvim buffer names, not the paths you opened
  - command: '^nvim\b.*--headless'
    section: End a headless nvim script on every path
    before: true
---
# marj development

Working on marj (`calebgregory/marj`, formerly pith), and writing and testing its nvim client.

## Worktrees and branches

`~/tools/marj` is a wt (gent) clone of `calebgregory/marj`: `.bare` holds the repository, and each
worktree is a directory beside it. `~/tools/marj/main` is the checkout the installed `marj` runs
from (an editable `uv tool` install). Never switch branches or edit there: develop in a worktree of
your own, `~/tools/marj/<branch>`, made by `lemonaid place open <branch>` with the root
`~/tools/marj`, or by hand with `git -C ~/tools/marj/.bare fetch origin && wt co <branch>
origin/main` from `~/tools/marj`. Remove it with `wt rm <branch>` once its work is merged. There
is no fork: `origin` is `calebgregory/marj` itself.

## A selection's range: check it against a yank

`getregionpos()` and `getregion()` report a visual selection without a final line break that a yank
of the same selection keeps. With `'selection'` inclusive, a selection that ends past its line's last
character (`$`, or an empty line) includes that line's break. With exclusive, a selection that ends
on column 1 of a later line includes the previous line's break, and a single position on an empty
line selects that line's break. With `old`, whether a yank keeps the break depends on where the
selection starts. Code that turns a selection into a range should compare its text with what `y`
takes, across these modes and around empty lines. marj's nvim client does this in
`src/marj/lsp/nvim/lua/marj/selection.lua`, and its test compares against yanks.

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
