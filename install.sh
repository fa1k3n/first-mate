#!/bin/sh
# Installs First Mate for one person: mate into ~/.local/bin and the skill into the agent's skills, both as links to
# this checkout, and the systemd user units of mate enable, written but not enabled. It can be run again; it never
# replaces a file or a link that is not its own.
# Usage: install.sh [--skills <folder>]   (the agent's folder of skills; ~/.claude/skills by default)
set -u

here=$(cd "$(dirname "$0")" && pwd -P) || exit 2
skills=$HOME/.claude/skills
usage='usage: install.sh [--skills <folder>]'

while [ $# -gt 0 ]; do
  case $1 in
    --skills)
      if [ $# -lt 2 ] || [ -z "$2" ]; then echo "install.sh: --skills needs a folder; $usage" >&2; exit 2; fi
      skills=$2; shift 2 ;;
    -h|--help) echo "$usage"; exit 0 ;;
    *) echo "install.sh: $1 is not an option; $usage" >&2; exit 2 ;;
  esac
done

# link <target> <link>: makes the link, or leaves it where it is already this one; refuses anything else.
link() {
  if [ -L "$2" ] && [ "$(readlink "$2")" = "$1" ]; then
    echo "already there: $2"
    return 0
  fi
  if [ -e "$2" ] || [ -L "$2" ]; then
    echo "install.sh: $2 is there and is not this checkout's link; move it away first" >&2
    return 1
  fi
  mkdir -p "$(dirname "$2")" && ln -s "$1" "$2" && echo "linked: $2 -> $1"
}

MARK='# Written by first-mate install.sh; the next run writes it again.'

# unit <name>: writes the unit from standard input under its marker, over a file of its own only.
unit() {
  f=$units/$1
  if [ -e "$f" ] || [ -L "$f" ]; then
    if [ -L "$f" ] || [ "$(head -n 1 "$f")" != "$MARK" ]; then
      cat >/dev/null
      echo "install.sh: $f is there and is not written by install.sh; move it away first" >&2
      return 1
    fi
  fi
  mkdir -p "$units" && { echo "$MARK"; cat; } >"$f.tmp.$$" && mv -f "$f.tmp.$$" "$f" && echo "written: $f"
}

case ${XDG_CONFIG_HOME:-} in
  /*) units=$XDG_CONFIG_HOME/systemd/user ;;
  *) units=$HOME/.config/systemd/user ;;
esac
# a % is a systemd specifier: doubled, it is itself
mate=$(printf '%s' "$HOME/.local/bin/mate" | sed 's/%/%%/g')
path=$(printf '%s' "${PATH:-/usr/local/bin:/usr/bin:/bin}" | sed 's/%/%%/g')

rc=0
link "$here/mate" "$HOME/.local/bin/mate" || rc=1
link "$here/skill" "$skills/first-mate" || rc=1
# no units where mate is not this checkout's link: they would run another file at boot
[ "$rc" = 0 ] || { echo "install.sh: no units written" >&2; exit 1; }
# what systemd would split or read otherwise in ExecStart= and Environment=: refused rather than quoted
case $HOME in
  *[[:space:]\\\"\'\$]*) echo "install.sh: the home folder has a space, a quote, a backslash or a \$, which a unit cannot hold; no units written" >&2; exit 1 ;;
esac
case ${PATH:-} in
  *[\\\"]*) echo "install.sh: PATH has a quote or a backslash, which a unit cannot hold; no units written" >&2; exit 1 ;;
esac

unit first-mate.service <<EOF_UNIT || rc=1
[Unit]
Description=First Mate: the watch as it last ran (mate enable; nothing after mate stop)
OnFailure=first-mate-stopped.service
StartLimitIntervalSec=600
StartLimitBurst=5

[Service]
Type=simple
WorkingDirectory=%h
Environment="PATH=$path"
ExecStart=$mate start --resume
Restart=on-failure
RestartSec=10
# A signal ends the watcher with 143 and leaves the watch on: no failure where systemd stops it, a restart where
# anything else does (a kill sends SIGTERM, which Restart=on-failure takes as clean).
SuccessExitStatus=143
RestartForceExitStatus=143
TimeoutStopSec=30
# The tmux server it starts lives in this unit: a restart of the watcher keeps the window and the agent.
KillMode=process

[Install]
WantedBy=default.target
EOF_UNIT

unit first-mate-stopped.service <<EOF_UNIT || rc=1
[Unit]
Description=First Mate: the push that it stopped (OnFailure= of first-mate.service)

[Service]
Type=oneshot
Environment="PATH=$path"
ExecStart=$mate stopped
EOF_UNIT

unit first-mate-check.service <<EOF_UNIT || rc=1
[Unit]
Description=First Mate: the push that it misses its checks, and a restart (first-mate-check.timer)

[Service]
Type=oneshot
Environment="PATH=$path"
ExecStart=$mate overdue first-mate.service
EOF_UNIT

unit first-mate-check.timer <<EOF_UNIT || rc=1
[Unit]
Description=First Mate: looks whether it misses its checks

[Timer]
OnBootSec=5min
OnUnitActiveSec=2min

[Install]
WantedBy=timers.target
EOF_UNIT

[ "$rc" = 0 ] || exit 1
case :${PATH:-}: in
  *":$HOME/.local/bin:"*) ;;
  *) echo "(add $HOME/.local/bin to PATH to run mate)" ;;
esac
