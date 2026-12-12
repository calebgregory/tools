# todo

## Bootstrap the other machine

On the other computer, after `git pull` in `~/tools`:

1. Run [clone-and-install-tools.sh](./dotfiles/bootstrap/clone-and-install-tools.sh).
   It installs `wt` from PyPI if it is missing, makes the wt clones of lemonaid and marj
   in `~/tools`, and installs the uv tools, both of those included. If the machine still
   has pith from lemonaid's `lsp` extra, follow marj's "Moving from pith"
   (`~/tools/marj/main/README.md`).
2. Link lemonaid's config if it isn't linked yet (`~/.config/lemonaid/config.toml`, made
   by [symlink-dotfiles.sh](./dotfiles/bootstrap/symlink-dotfiles.sh)). The nvim and emacs
   configs in `dotfiles/` already load marj's clients.
3. Follow [migrating a machine](./lemons/README.md): rename the `[claude.*]` tables in
   `~/tools/.env.toml` to `[lemons.*]`, remove `~/.claude/rules` if it is a link, and run
   the bootstraps, lemonaid's included, then `lemonaid skills install`. `tools.env` no
   longer reads the `[claude]` tables, so until the rename the bootstraps see no project
   mappings.

## Remove the `principles` symlink

`principles` is a symlink to `docs/craft`, kept for links from outside this repo. About
50 finished briefs and notes in the work vault still name it. Remove the symlink when nothing
outside the repo needs it.
