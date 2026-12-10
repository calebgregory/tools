# tools

Personal CLIs, one package. The commands are listed in `[project.scripts]` in [pyproject.toml](./pyproject.toml); each takes `--help`.

## Install

```sh
uv tool install --force -e ~/tools/main
```

`-e` points the install at this working tree, so edits take effect without a reinstall. Adding or renaming a command in `pyproject.toml` does need a reinstall. On a new machine, [install-uv-tools.sh](../dotfiles/bootstrap/install-uv-tools.sh) runs this with the other tools.

## Configure

Commands read their settings from `~/tools/.env.toml`, which is gitignored. The first command that needs it copies [.env.template.toml](../.env.template.toml) there and asks you to fill it out. [env.py](./src/tools/env.py) reads it.

## Background agents (launchd)

A command that should run on its own installs its own launchd agent; you don't write or load a plist by hand. Today that is `share-to-relay`:

```sh
share-to-relay install
```

That writes `~/Library/LaunchAgents/local.share-to-relay.plist` and loads it with `launchctl bootstrap gui/$UID`, replacing the agent if it is already loaded. launchd starts it again at every login. The agent runs `~/.local/bin/share-to-relay`, so install the package first. Run `install` again after you edit the shares in `.env.toml` by hand; `add` and `remove` run it for you.

To check on the agent, or remove it:

```sh
launchctl print gui/$UID/local.share-to-relay        # state, last exit code
tail ~/Library/Logs/share-to-relay.log                # what it copied
launchctl bootout gui/$UID/local.share-to-relay && rm ~/Library/LaunchAgents/local.share-to-relay.plist
```

## share-to-relay

Keeps one-way copies of local files in the work vault, so coworkers can read them through Relay. Each copy starts with a header saying that edits to it are overwritten. The agent copies a file within about ten seconds of a save; launchd waits at least ten seconds between runs.

```sh
share-to-relay add ~/tools/lemons/_shared/global/know-how/for-lemons/tools/duckdb.md ml-collab/lemons/me/duckdb.md   # dest is relative to [vault.work] root
share-to-relay list                                                              # each share, and whether its copy is current
share-to-relay remove ml-collab/lemons/me/duckdb.md                              # --delete-copy also deletes it in Relay
```

`sync-vault` is the other way to work with a shared folder: an interactive two-way merge, for files that both you and coworkers edit.
