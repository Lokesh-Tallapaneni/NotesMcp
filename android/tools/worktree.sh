#!/usr/bin/env bash
# Create or remove a parallel working copy for one agent/task.
# Usage: tools/worktree.sh add <name> [base-branch]   -> D:/dev/wt/android-<name> on branch agent/<name>
#        tools/worktree.sh remove <name>
#        tools/worktree.sh list
# The debug build in a worktree gets the application id suffix ".<name>" automatically (see phone.sh),
# so installs from different worktrees never overwrite each other on the phone.
set -euo pipefail

MAIN="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && { pwd -W 2>/dev/null || pwd; })"
WT_ROOT="D:/dev/wt"

die() { echo "worktree.sh: error: $*" >&2; exit 1; }

valid_name() { [[ "$1" =~ ^[a-z][a-z0-9]{1,15}$ ]] || die "name must be 2-16 chars, lowercase letters/digits, starting with a letter (it becomes the app id suffix)"; }

sub="${1:-}"; [ $# -gt 0 ] && shift
case "$sub" in
  add)
    name="${1:-}"; base="${2:-main}"
    [ -n "$name" ] || die "usage: worktree.sh add <name> [base-branch]"
    valid_name "$name"
    dir="$WT_ROOT/android-$name"
    [ ! -e "$dir" ] || die "$dir already exists"
    mkdir -p "$WT_ROOT"
    git -C "$MAIN" worktree add "$dir" -b "agent/$name" "$base"
    echo "created $dir on branch agent/$name (debug app id suffix .$name)"
    echo "next: cd $dir && source tools/env.sh && tools/phone.sh run first"
    ;;
  remove)
    name="${1:-}"; [ -n "$name" ] || die "usage: worktree.sh remove <name>"
    valid_name "$name"
    git -C "$MAIN" worktree remove --force "$WT_ROOT/android-$name"
    echo "removed worktree $name (branch agent/$name kept; delete with: git branch -D agent/$name)"
    ;;
  list) git -C "$MAIN" worktree list ;;
  *) die "usage: worktree.sh <add|remove|list> ..." ;;
esac
