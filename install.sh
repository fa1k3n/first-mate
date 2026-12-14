#!/bin/sh
# Installs First Mate for one person: mate into ~/.local/bin and the skill into the agent's skills, both as links to
# this checkout. It can be run again; it never replaces a file or a link that is not its own.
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

rc=0
link "$here/mate" "$HOME/.local/bin/mate" || rc=1
link "$here/skill" "$skills/first-mate" || rc=1
[ "$rc" = 0 ] || exit 1
case :${PATH:-}: in
  *":$HOME/.local/bin:"*) ;;
  *) echo "(add $HOME/.local/bin to PATH to run mate)" ;;
esac
