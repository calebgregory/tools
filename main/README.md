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

A command that should run on its own installs its own launchd agent, through [launchd.py](./src/tools/launchd.py); you don't write or load a plist by hand. Today those are `share-to-relay` and [`morning-brief`](#run-it-every-morning). For `share-to-relay`:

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

### Choose what it reads

These settings under `[morning-brief]` hold for every run, scheduled or by hand, and a change counts from the next run:

- `sources` lists what it reads: `slack`, `outlook` (mail and calendar), `github` and `notes`. Leave one out and Claude doesn't get its tools, and the page leaves the section off.
- `slack-dms` says whether it may read your direct and group messages. It is off unless you turn it on. While it is off, the hook refuses a Slack search that doesn't leave them out, and opens threads only in channels that such a search found. If the hook itself fails, the call is blocked; that needs Claude Code 2.1.295 or later, so the brief won't read messages with an older one.

### Run it every morning

```sh
morning-brief install      # the launchd agent; `morning-brief uninstall` removes it
```

It makes a page at `at` (23:45 at the latest) on your `workdays`, once `scheduled = true` is set, and a notification says when the page is ready or what went wrong. If the Mac was asleep then, it runs when the Mac wakes. It tries once a day, so a failed run isn't paid for again; run `morning-brief` yourself to try again. The log is `~/Library/Logs/morning-brief.log`.

### Mute an item

```sh
morning-brief mute 3 7     # hide items 3 and 7, numbered as on the page
morning-brief muted        # what is muted, numbered for unmute
morning-brief unmute 1
```

The numbers belong to the brief, so muting one item doesn't renumber the rest, and the page is drawn again at once. A muted item comes back when something new happens on it: a later reply in its Slack thread, a push to its PR, a new review comment or another reason the PR needs you, a later mention, or another due date. A new email is an item of its own. Two items from one message can't be muted, since nothing tells them apart.

An item you mute stays on that day's page, checked off, so you can see it and unmute it there; the next brief hides it.

### Check items off

`morning-brief install` also runs a small server that shows the page at `http://127.0.0.1:8765/` (`port` under `[morning-brief]` changes the port), with a checkbox on each item. Checking one mutes it and unchecking it unmutes it, as the commands above do. `--show` opens that address while the server answers, and the file otherwise, and `install` draws the last page again so that it has the checkboxes (if a run holds the page then, it says to run `morning-brief --redraw` afterwards). Checking off a todo mutes it in the brief and leaves your notes as they are. The page opened as a file has no checkboxes. The server's log is `~/Library/Logs/morning-brief-server.log`.

The server answers only on 127.0.0.1, and only its own page can check items off: every check carries the page's origin and a token that the server makes when it starts and puts only in the page it shows. After the server restarts, reload the page.

### Change the look

Edit [page.html.j2](./src/tools/morning_brief/page.html.j2) and run `morning-brief --redraw`.

## slackwatch

Finds Slack threads you should speak into or know about, by having Claude judge them against a Markdown note of your topics. It doesn't alert yet. Each check rewrites `open.md` in `reports-dir` with everything still open, and you check items off there.

```sh
slackwatch check              # judge what's new since the last check
slackwatch install            # check every 15 minutes in your workdays and hours (launchd)
slackwatch items --json       # open items, for the morning brief
slackwatch backtest --days 30 # replay a past period, to see what it would have flagged
```

It reads public channels you are in, with the session that `lemonaid slack signin` saved, and sends their text to Claude through your Claude Code login. It can't write to Slack. Settings are under `[slack.watch]` and `[me]` in `.env.toml`. Each run writes a new report in `reports-dir`; reports hold Slack content, so keep that folder out of any shared repo. Verdicts are kept in `~/.local/state/slackwatch/` for 90 days, so a second run with the same note asks only about what is new. The items and your checkmarks are kept there too, in `state.sqlite`.

Each topic in the note is a `## ` heading with a `role:` line (`owner`, `active`, `contributor` or `following`) and whatever prose helps Claude judge. Anything below a `## Suggestions` heading is ignored.

## share-to-relay

Keeps one-way copies of local files in the work vault, so coworkers can read them through Relay. Each copy starts with a header saying that edits to it are overwritten. The agent copies a file within about ten seconds of a save; launchd waits at least ten seconds between runs.

```sh
share-to-relay add ~/tools/docs/tools/data-processing.md ml-collab/lemons/me/data-processing.md   # dest is relative to [vault.work] root
share-to-relay list                                                              # each share, and whether its copy is current
share-to-relay remove ml-collab/lemons/me/duckdb.md                              # --delete-copy also deletes it in Relay
```

`sync-vault` is the other way to work with a shared folder: an interactive two-way merge, for files that both you and coworkers edit.
