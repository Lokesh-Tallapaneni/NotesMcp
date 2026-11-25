# Privacy hooks

Git hooks that stop personal details, remote-access details and phone details from being
committed or pushed.

| Hook | Checks |
|---|---|
| `pre-commit` | the staged diff (added lines only), staged file names, your git identity |
| `commit-msg` | the commit message |
| `pre-push` | refuses any push to `main` or `master` (use a pull request), then checks every commit about to leave the machine: author, committer, message, files, added lines |

## Install (once per clone)

```sh
sh .githooks/install.sh
```

This copies the hooks into the repository's hooks folder (shared by all worktrees) and creates a
local denylist if you have none.

## What is blocked

Built in (no personal values): access tokens and private keys, `ssh`/`scp`/`sshpass`/`plink`/`pscp`
commands and host-key flags, public IP addresses, e-mail addresses that are not placeholders,
phone numbers and IMEI-like numbers, home-directory paths, credential-style file names (`.env`,
`*.pem`, `keys.txt`, `local.properties`, build-server tools and `scripts/`), and commit author
e-mails that are not a GitHub noreply address.

Your own details go in a **local denylist that is never committed**:
`~/.config/notesmcp/personal-denylist.txt` (or `$PERSONAL_DENYLIST`, or
`<repo>/.git/personal-denylist.txt`). One case-insensitive regular expression per line;
`allow:<regex>` lines are removed from the text first (public handle, noreply address). See
`denylist.example.txt`.

## When it is wrong

- A line that is a genuine placeholder: add a trailing `personal-scan: allow` comment.
- A whole value that is fine: add an `allow:` line to your local denylist.
- Bypass on purpose: `git commit --no-verify` / `git push --no-verify` or `SKIP_PERSONAL_SCAN=1`.

## Audit

```sh
python .githooks/personal_scan.py tree      # every tracked file
python .githooks/personal_scan.py files PATH...
```

The hooks cannot protect other clones or the GitHub web editor; server-side checks (push
protection, secret scanning) are the second line of defence.

## Pushes to main need a pull request

`pre-push` refuses a push whose target is `main` or `master` (including `branch:main`, a delete, and
`--all`). Push a branch and open a pull request instead:

```sh
git push -u origin <your-branch>
gh pr create
```

Merging happens on GitHub. For one deliberate direct push: `ALLOW_PUSH_TO_MAIN=1 git push ...`.
GitHub's own branch protection would enforce this on the server, but it needs a paid plan for a
private repository.

`.claude/hooks/no_push_to_main.py` (registered in `.claude/settings.json`) stops Claude Code from running
such a push at all. It ignores `ALLOW_PUSH_TO_MAIN`: only the owner, typing the push, may override.
