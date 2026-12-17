<p align="center"><img src="docs/first-mate.svg" width="128" alt="First Mate"></p>

# First Mate

First Mate keeps one person's watch while they are away. It is that person's agent, not the organisation's.

## What it is for

- It watches the person's own pull requests: their checks, their conflicts, whether they are ready.
- It asks the person by comment when a decision is theirs, and acts on their answer.
- It works within the limits the person sets: how much it may decide alone, how often it looks.
- It tells the person what is left for them, first.

## What it is not

- Not a scheduler. It runs as one of the person's jobs, on any machine of theirs or as a long-running job on Bosun (fa1k3n/bosun), which knows nothing of what it does.
- Not a reviewer of its own work, and it never merges.
- Not tied to one model: the agent it runs is a setting, so a team that allows only another assistant can use it too.

## The test

A feature belongs here only if it acts for one person, across that person's work, while they are away. What a machine or a queue needs is Bosun's; the rules of the work are Watchbill's (fa1k3n/watchbill).

## Install

You need Python 3.9 or later, `tmux`, `gh` (logged in), and `curl` for pushes.

```sh
git clone <this repository> && cd first-mate
./install.sh                      # mate into ~/.local/bin, the skill into ~/.claude/skills/first-mate
./install.sh --skills <folder>    # another agent's folder of skills
```

Both are links to the checkout, so a `git pull` updates them. Where both links are made, `install.sh` also writes the systemd user units of `mate enable` (below) into `~/.config/systemd/user` (or under `$XDG_CONFIG_HOME`), with the `PATH` it is run with, and enables none of them; it writes none where a link was refused, where the home folder has a space, a quote, a backslash or a `$`, or where `PATH` has a quote or a backslash, which a unit cannot hold. It can be run again; it never replaces a file that is not its own link or unit.

## Settings

One file, `~/.config/first-mate/config.yml` (or under `$XDG_CONFIG_HOME`). It is a small part of YAML: `key: value`, lists as `[a, b]` or as `- a` lines, and comments. Anything else is refused.

```yaml
repositories: [example/repo, example/other]   # watched, in this order; a bare issue number is of the first
owner: example-owner          # the person's account: only its comments are answers
bot: example-bot              # the account the agent posts as, and whose approval counts
agent: [claude, --model, opus]   # the agent command; another assistant's is set the same way
brief: ~/first-mate-brief.md  # what the agent is told to read and run
interval: 4                   # minutes between two looks, 2 to 30 (4 by default)
autonomy: recommend           # watch, recommend (the default) or act
tmux_session: mate            # the tmux session the window mate opens in (mate by default)
workdir: ~/projects/repo      # the folder the window opens in; by default the one mate start is run in
start_wait: 15                # seconds the agent is given to start before the brief is typed
bosun_url: https://bosun.example   # optional; the Bosun that pushes go through, an http or https address
bosun_token: example-token    # optional; that Bosun's token, a secret, never printed
```

The pushes go through Bosun (fa1k3n/bosun) to the browsers that have its notifications turned on. `bosun_url` is the address of its page, as this machine reaches it, and `bosun_token` the token its page asks for, with no quote, backslash or space. That token is also what acts on Bosun, so keep the file to yourself: `chmod 600 ~/.config/first-mate/config.yml`. With `http` the token and the words cross the network as they are, so use that only on a network you trust. With no `bosun_url` nothing is pushed, and the rest works as before; with no `bosun_token` a push is refused and says so.

The old keys `ntfy_server` and `ntfy_topic` are no longer used: a file that has them is read, and `mate` says so once.

The levels of autonomy:

- `watch`: reports and asks; decides nothing.
- `recommend`: takes the recommended option where it follows from something written; has conflicts rebased, red checks fixed; builds what the brief names once the awaited issues are merged.
- `act`: all of recommend, and takes up open issues of the next milestone that have no open question.

At every level, never: merging, signing, accepting a plan, deleting, changing a JSON format, installing.

## The commands

- `mate start [-d] [--every <minutes>] [--autonomy <level>] [<issue>...]`: opens the window `mate` in the tmux session, starts the agent there and types "Read <brief> and run it.". The window opens in `workdir:`, or in the folder `mate start` is run in: one where the agent starts without a question (Claude Code asks whether a folder is trusted, and nobody is there to answer). Where the agent is not running after `start_wait`, nothing is typed, and where it ends as the brief is typed (the Enter answered its question), nothing more is: `mate start` says the window's last lines, closes it and ends with 1. The issues are those awaited: a number (of the first repository) or `owner/name#number`. The watcher runs in the foreground of `mate start` until `mate stop` or a signal ends it, so that it can run as a long-running job; with `-d` it runs as a process of its own beside the window. Refused while a window `mate` is open. The window is always in the default tmux server (the one of `TMUX_TMPDIR`), the one the unit finds at boot, even where `mate` is run from a window of another server; `mate` closes its own window alone, never a session or a server.
- `mate stop`: ends the watcher, sends `/exit` to the agent and closes the window.
- `mate status`: running or not, since when, the autonomy, the last change, and what is left for you: the open `[decide]` questions and the pull requests ready.
- `mate check`: looks now, and types the changes into the window.
- `mate notify <title> <message> <url>`: one push through Bosun, for the agent. The title and the message are made one line each and cut to 120 and 500 characters, with a `…`; the url must be an `https` address. It ends with 1, and says why, where no browser took it: no Bosun or no token is set, Bosun does not answer or refuses it, or no browser has notifications turned on.
- `mate enable` and `mate disable`: whether it starts at boot (below). `mate status` says which.

Exit status: 0 done or running, 1 refused or not running, 2 used wrongly or not set up.

The watcher looks with `gh` at the open pull requests of each repository (draft, conflicts, checks, the bot's approval), the issues awaited, the issues opened since the start, and the bot's `[decide]` comments with the person's answers after them. The first look says only what needs acting on; later ones say what changed. Each change is typed into the window as one line, `[mate] <what changed>`. Where the window is not there, nothing is typed and the change waits for it. Where a Bosun is set, a pull request that becomes ready, and the window gone, are pushed to the phone.

The state is one file, `~/.local/state/first-mate/state.json` (or under `$XDG_STATE_HOME`): on or off, since when, the issues awaited, the autonomy, the watcher's process, and what the last look saw. Beside it, `folder` holds the folder of the window, for the start at boot, and `old-keys` says that the old keys were told of.

## At boot

On a machine with no Bosun (on one with it, it can run as a long-running job of Bosun's instead), `mate enable` has systemd start it at boot, as it last ran:

- `first-mate.service` runs `mate start --resume`. Where the watch is on, that goes on with its issues, autonomy, interval and since; where the window `mate` is gone, it opens it, in `workdir:` or the folder of that `mate start`, starts the agent and types the brief, and where it is there it only watches. Where the agent does not start, it ends with 1, a failure that systemd restarts. After `mate stop` (the watch off), it starts nothing. A signal ends the watcher but not the watch (exit 143), so a shutdown is not a `mate stop`; a watcher killed by anything but systemd is restarted (`Restart=on-failure`, 5 starts in 10 minutes).
- Where the restarts are spent, `OnFailure=` runs `first-mate-stopped.service`: one push, naming the host, since when it ran and the last lines of its log, `~/.local/state/first-mate/log`, the newest first. Where the window `mate` is gone, the watcher pushes the same.
- `first-mate-check.timer` looks every 2 minutes: where no check was tried for three intervals while the watch is on, it pushes once for those missed checks, ends the watcher that hangs (the unit's, or one of `mate start -d`) and restarts the service. A Mate that hangs is caught as well as one that ends.
- Where another watcher holds the watch (one of `mate start` run by hand), `mate start --resume` leaves it and ends with 0. A failed push is sent again at the next pass; a unit that fails again with no check made between sends nothing more.

For it to start with nobody logged in, the user needs linger: `loginctl enable-linger <user>`. `mate enable` says so where it is off. `mate enable` takes effect at the next boot; before that, `systemctl --user start first-mate` takes over a watch that is on and whose watcher is gone.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

They use a fake `tmux`, `gh`, `curl`, `systemctl` and `loginctl`, and a temporary home; nothing real is asked.

## Licence

Apache 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE).
