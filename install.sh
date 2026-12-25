#!/bin/bash
# Install or update the agent settings on this machine. Safe to run again.
#   install.sh                  create the links, folders and ~/.claude/settings.json; back up any file that is in the way
#   install.sh --check          change nothing, report problems, and exit 1 if there are any
#   install.sh --move-history   also move ~/data/agent-audit to its new place
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd -P)"
EXPECTED="$HOME/repos/agent-settings"
DATA="$HOME/data/agentic-code"
OLD_HISTORY="$HOME/data/agent-audit"
HISTORY="$DATA/session-history"
STAMP="$(date +%Y%m%d-%H%M%S)"
CHECK=0 MOVE=0 PROBLEMS=0

for a in "$@"; do
  case "$a" in
    --check) CHECK=1 ;;
    --move-history) MOVE=1 ;;
    *) sed -n '2,5p' "$0"; exit 2 ;;
  esac
done

problem() { echo "PROBLEM  $1"; PROBLEMS=$((PROBLEMS + 1)); }

link() { # link <source> <target>
  if [ -L "$2" ] && [ "$(readlink "$2")" = "$1" ]; then return; fi
  if [ $CHECK = 1 ]; then problem "$2 is not linked to $1"; return; fi
  mkdir -p "$(dirname "$2")"
  if [ -L "$2" ] || [ -e "$2" ]; then
    mv "$2" "$2.bak-$STAMP"
    echo "backup   $2.bak-$STAMP"
  fi
  ln -s "$1" "$2"
  echo "linked   $2"
}

folder() {
  if [ -d "$1" ]; then return; fi
  if [ $CHECK = 1 ]; then problem "$1 does not exist"; else mkdir -p "$1"; echo "created  $1"; fi
}

if [ "$REPO" != "$EXPECTED" ]; then
  echo "This repository must be at $EXPECTED, because the hooks use that path. It is at $REPO."
  exit 1
fi
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  echo "python3 3.11 or newer is required."
  exit 1
fi

link "$REPO/global/AGENTS.md" "$HOME/.claude/CLAUDE.md"
link "$REPO/global/AGENTS.md" "$HOME/.codex/AGENTS.md"
link "$REPO/codex/hooks.json" "$HOME/.codex/hooks.json"
link "$REPO/skills" "$HOME/.agents/skills"
for l in "$HOME"/.claude/skills/*; do # links to skills that this repository no longer has
  if [ -L "$l" ] && [ ! -e "$l" ] && [ "$(dirname "$(readlink "$l")")" = "$REPO/skills" ]; then
    if [ $CHECK = 1 ]; then problem "$l is a link to a removed skill"; else rm "$l"; echo "removed  $l"; fi
  fi
done
for d in "$REPO"/skills/*/; do
  link "${d%/}" "$HOME/.claude/skills/$(basename "$d")"
done
link "$REPO/bin/p" "$HOME/.local/bin/p"
link "$REPO/githooks/pre-push" "$REPO/.git/hooks/pre-push"
folder "$HOME/projects"
if [ $CHECK = 1 ]; then
  python3 "$REPO/bin/settings.py" check || PROBLEMS=$((PROBLEMS + 1))
else
  python3 "$REPO/bin/settings.py" install || problem "~/.claude/settings.json was not written"
fi

if [ -d "$OLD_HISTORY" ] && [ ! -e "$HISTORY" ]; then
  if [ $MOVE = 1 ] && [ $CHECK = 0 ]; then
    mkdir -p "$DATA"
    mv "$OLD_HISTORY" "$HISTORY"
    [ -f "$HISTORY/archive.log" ] && mv "$HISTORY/archive.log" "$HISTORY/save.log"
    echo "moved    $OLD_HISTORY to $HISTORY"
  else
    problem "the session history is still in $OLD_HISTORY; run: install.sh --move-history"
  fi
elif [ -d "$OLD_HISTORY" ]; then
  problem "both $OLD_HISTORY and $HISTORY exist; combine them by hand"
fi
folder "$DATA/knowledge"

[ -e "$HOME/.codex/AGENTS.override.md" ] && problem "~/.codex/AGENTS.override.md exists, so Codex ignores the global rules"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) problem "$HOME/.local/bin is not in PATH, so the shell cannot find p" ;; esac
if [ "$(cd "$REPO" && cd "$(git rev-parse --git-path hooks)" && pwd -P)" != "$REPO/.git/hooks" ]; then
  problem "git uses another folder for hooks (core.hooksPath), so the check for private data does not run before a push"
fi
python3 - "$REPO" <<'PY' || problem "config.local.toml has no private_words, so a push is not checked for private names"
import sys
sys.path.insert(0, sys.argv[1] + "/lib")
import tasklib
sys.exit(not tasklib.config().get("private_words"))
PY
for c in claude codex; do command -v $c >/dev/null || problem "$c is not installed"; done

echo "$PROBLEMS problem(s). Codex runs new or changed hooks only after you trust them: open /hooks in Codex."
[ $PROBLEMS = 0 ]
