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

## morning-brief

Writes one HTML page of what needs you today: your meetings, then at most five items each from Slack, email, GitHub, and your own todos and promises.

```sh
morning-brief            # read everything and write today's page; takes two or three minutes
morning-brief --show     # and open it
morning-brief --redraw   # draw the last page again from its saved items, after a change to the template
```

The page is `latest.html` in `pages-dir`, with a dated copy and the items behind it (`.json`) beside it. The `.json` also lists what Claude left out as already settled, and why, so you can check it when something is missing. Settings are under `[morning-brief]` and `[me]` in `.env.toml`.

Headless Claude reads Slack and Outlook through your claude.ai connectors, on your Claude Code login, so both have to be connected at [claude.ai](https://claude.ai/customize/connectors). It can only search and read: a hook blocks every other tool. Set `slack-user-id` under `[me]`, so the brief can check that the searches were about you. GitHub comes from `gh`, and the number of lemons waiting on you from `lemonaid`. A source that can't be read, or was read only in part, says so on the page.

To change the look, edit [page.html.j2](./src/tools/morning_brief/page.html.j2) and run `morning-brief --redraw`.

## slackwatch

Finds Slack threads you should speak into or know about, by having Claude judge them against a Markdown note of your topics. Today it only replays a past period, to show what it would have flagged:

```sh
slackwatch backtest --days 30
```

It reads public channels you are in, with the session that `lemonaid slack signin` saved, and sends their text to Claude through your Claude Code login. It can't write to Slack. Settings are under `[slack.watch]` and `[me]` in `.env.toml`. Each run writes a new report in `reports-dir`; reports hold Slack content, so keep that folder out of any shared repo. Verdicts are kept in `~/.local/state/slackwatch/` for 90 days, so a second run with the same note asks only about what is new.

Each topic in the note is a `## ` heading with a `role:` line (`owner`, `active`, `contributor` or `following`) and whatever prose helps Claude judge. Anything below a `## Suggestions` heading is ignored.

## share-to-relay

Keeps one-way copies of local files in the work vault, so coworkers can read them through Relay. Each copy starts with a header saying that edits to it are overwritten. The agent copies a file within about ten seconds of a save; launchd waits at least ten seconds between runs.

```sh
share-to-relay add ~/tools/docs/tools/data-processing.md ml-collab/lemons/me/data-processing.md   # dest is relative to [vault.work] root
share-to-relay list                                                              # each share, and whether its copy is current
share-to-relay remove ml-collab/lemons/me/duckdb.md                              # --delete-copy also deletes it in Relay
```

`sync-vault` is the other way to work with a shared folder: an interactive two-way merge, for files that both you and coworkers edit.
