#!/bin/sh
# Installs the privacy hooks into this repository (shared by all its worktrees) and makes sure a
# local denylist exists. Run once per clone:  sh .githooks/install.sh
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
COMMON="$(git rev-parse --git-common-dir)"
HOOKS="$COMMON/hooks"
if [ -n "$(git config --get core.hooksPath || true)" ]; then
  echo "note: core.hooksPath is set ($(git config --get core.hooksPath)); git ignores $HOOKS." >&2
fi
mkdir -p "$HOOKS"
for f in pre-commit commit-msg pre-push personal_scan.py; do
  cp "$SRC/$f" "$HOOKS/$f"
  chmod +x "$HOOKS/$f"
done
DENY="${PERSONAL_DENYLIST:-$HOME/.config/notesmcp/personal-denylist.txt}"
if [ ! -f "$DENY" ] && [ ! -f "$COMMON/personal-denylist.txt" ]; then
  mkdir -p "$(dirname "$DENY")"
  cp "$SRC/denylist.example.txt" "$DENY"
  echo "created $DENY from the example: edit it and add YOUR names, e-mails, hosts and device ids."
fi
echo "privacy hooks installed in $HOOKS (pre-commit, commit-msg, pre-push)."
