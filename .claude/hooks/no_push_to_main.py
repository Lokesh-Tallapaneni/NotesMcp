"""Claude Code PreToolUse hook: refuse a `git push` that would update main or master.

Reads the tool call as JSON on stdin. Exit 2 blocks the call and the message on stderr goes back to
the model; exit 0 lets it through. The git pre-push hook is the backstop for every other tool.
This hook ignores ALLOW_PUSH_TO_MAIN on purpose: only the owner, typing the push, may override.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys

PROTECTED = {"main", "master"}
MESSAGE = (
    "Blocked: pushing to main needs a pull request. Push a branch "
    "('git push -u origin <branch>') and run 'gh pr create'; merging is done on GitHub. "
    "If the owner really wants a direct push, they type it themselves "
    "(ALLOW_PUSH_TO_MAIN=1 git push ...)."
)


def _current_branch(cwd_args: list[str]) -> str:
    out = subprocess.run(
        ["git", *cwd_args, "branch", "--show-current"], capture_output=True, text=True, check=False
    )
    return out.stdout.strip()


def _push_args(tokens: list[str]) -> tuple[list[str], list[str]] | None:
    """Return (git options before `push`, arguments after it) when the segment is a git push."""
    i = 0
    while i < len(tokens) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[i]):
        i += 1  # leading VAR=value assignments
    if i >= len(tokens) or tokens[i] != "git":
        return None
    i += 1
    options: list[str] = []
    while i < len(tokens) and tokens[i] != "push":
        if tokens[i] in {"-C", "-c", "--git-dir", "--work-tree"} and i + 1 < len(tokens):
            options += tokens[i : i + 2]
            i += 2
        elif tokens[i].startswith("-"):
            options.append(tokens[i])
            i += 1
        else:
            return None  # another git subcommand
    return (options, tokens[i + 1 :]) if i < len(tokens) else None


def _targets_protected(options: list[str], args: list[str]) -> bool:
    if any(a in {"--all", "--mirror"} or a.startswith("--mirror") for a in args):
        return True
    positional = [a for a in args if not a.startswith("-")]
    refspecs = positional[1:]
    if not refspecs:
        cwd_args = [
            o for k in range(0, len(options) - 1) if options[k] == "-C" for o in options[k : k + 2]
        ]
        return _current_branch(cwd_args) in PROTECTED
    for spec in refspecs:
        dest = spec.lstrip("+").split(":")[-1]
        dest = dest.removeprefix("refs/heads/")
        if dest in PROTECTED:
            return True
    return False


def blocked(command: str) -> bool:
    for segment in re.split(r"&&|\|\||[;|\n]", command):
        try:
            tokens = shlex.split(segment, posix=True)
        except ValueError:
            continue
        parsed = _push_args(tokens)
        if parsed and _targets_protected(*parsed):
            return True
    return False


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    command = str((payload.get("tool_input") or {}).get("command", ""))
    if blocked(command):
        print(MESSAGE, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
