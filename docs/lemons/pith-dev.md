---
package: pith-dev
load-when:
  - edit: '**/src/pith/**/*.lua'
    section: 'A selection''s range: check it against a yank'
  - edit: '**/tests/pith/**/*.lua'
    section: Compare nvim buffer names, not the paths you opened
  - command: '^nvim\b.*--headless'
    section: End a headless nvim script on every path
    before: true
---
# pith development

Writing and testing pith's nvim client.

## A selection's range: check it against a yank

`getregionpos()` and `getregion()` report a visual selection without a final line break that a yank
of the same selection keeps. With `'selection'` inclusive, a selection that ends past its line's last
character (`$`, or an empty line) includes that line's break. With exclusive, a selection that ends
on column 1 of a later line includes the previous line's break, and a single position on an empty
line selects that line's break. With `old`, whether a yank keeps the break depends on where the
selection starts. Code that turns a selection into a range should compare its text with what `y`
takes, across these modes and around empty lines. pith's nvim client does this in
`src/pith/lsp/nvim/lua/pith/selection.lua` (in the lemonaid repo), and its test compares against yanks.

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
