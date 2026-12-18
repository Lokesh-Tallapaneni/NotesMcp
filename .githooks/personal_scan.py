#!/usr/bin/env python3
"""Block commits and pushes that carry personal, remote-access or phone details.

Generic rules live here (secrets, remote-login commands, public IPs, unknown e-mail
addresses, phone numbers, home paths, credential file names, author identity). Anything
that names a real person, host or device belongs in a LOCAL denylist that is never
committed (see README.md), so this file stays safe to publish.

Modes: staged | message FILE | push | files PATH... | tree
Bypass (deliberately noisy): git commit/push --no-verify, or SKIP_PERSONAL_SCAN=1.
"""

from __future__ import annotations

import ipaddress
import os
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

ZERO = "0" * 40
# Files that legitimately hold detection patterns and fake values.
EXEMPT_PREFIXES = (".githooks/", "tests/hooks/")
SECRET_RULES: tuple[tuple[str, str], ...] = (
    ("github-token", r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})"),
    ("notion-token", r"\bntn_[A-Za-z0-9]{30,}"),
    ("slack-token", r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    ("openai-style-key", r"\bsk-[A-Za-z0-9]{32,}"),
    ("google-api-key", r"\bAIza[0-9A-Za-z_-]{30,}"),
    ("aws-access-key", r"\bAKIA(?!IOSFODNN7EXAMPLE)[0-9A-Z]{16}\b"),
    ("private-key", r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    ("notesmcp-api-key", r"\bnmcp_[A-Za-z0-9_-]{8}\.[A-Za-z0-9_-]{30,}"),
)
REMOTE_RULES: tuple[tuple[str, str], ...] = (
    ("ssh-command", r"\bssh\s+(?:-\S+\s+)*[\w.-]+@[\w.-]+"),
    ("scp-command", r"\bscp\s+(?:\S+\s+)*?[\w.-]+@[\w.-]+:"),
    ("ssh-public-key", r"\bssh-(?:rsa|ed25519|dss)\s+AAAA"),
    ("ssh-url", r"\bssh://[\w.-]+@"),
    ("sshpass", r"\bsshpass\b"),
    ("putty-tools", r"(?<![\w.])(?:plink|pscp)(?:\.exe)?\b"),
    ("ssh-hostkey-flag", r"\s-hostkey\b"),
    ("password-flag", r"\s-pw\s+\S+"),
    ("sudo-stdin", r"\bsudo\s+-S\b"),
)
PHONE_RULES: tuple[tuple[str, str], ...] = (
    (
        "phone-number-intl",
        r"(?<![\w.+])\+\d{1,3}[ -]?\(?\d{2,5}\)?[ -]?\d{3,5}[ -]?\d{3,5}(?![\w.])",
    ),
    ("phone-number-in-mobile", r"(?<![\w.+-])(?:0|91)?[6-9]\d{9}(?![\w.-])"),
    ("imei-like", r"(?<![\w.])\d{15}(?![\w.])"),
)
PATH_RULES: tuple[tuple[str, str], ...] = (
    (
        "windows-home-path",
        r"[A-Za-z]:[\\/]+Users[\\/]+(?!USER\b|user\b|Public\b|Default\b|<)[^\\/\s\"'`<>]+",
    ),
    ("unix-home-path", r"(?<![\w.])/(?:home|Users)/(?!user\b|runner\b|USER\b|<)[A-Za-z][\w.-]+/"),
)
EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
IPV4_RE = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.]*\w)")
ALLOWED_EMAIL = re.compile(
    r"(?:@(?:[\w-]+\.)?example\.(?:com|org|net|test|ai)$|@users\.noreply\.github\.com$|"
    r"^noreply@(?:github|anthropic)\.com$|@(?:org|corp|contoso|db)\.(?:com|host)$|"
    r"@db\.example$|^git@github\.com$|@[a-z]\.[a-z]$|@db\.host\d*$)",
    re.IGNORECASE,
)
# "@" followed only by dotted numbers is an IP login or a pinned version, not an e-mail.
IP_HOST_RE = re.compile(r"@\d+(?:\.\d+)+$")
KOTLIN_LABEL = re.compile(r"\b(?:this|return|break|continue|super)@\w+")
# Documented test values that are not anyone's server.
ALLOWED_IPS = {"8.8.8.8", "9.9.9.9", "1.1.1.1", "1.2.3.4", "185.199.109.133", "192.169.1.1"}
ALLOWED_IP_PATTERNS = (
    r"^172\.(?:15|32)\.",
    r"^100\.(?:63|128)\.",
    r"^100\.64\.0\.\d+$",
    r"^100\.127\.255\.254$",
    r"^192\.0\.2\.",
    r"^198\.51\.100\.",
    r"^203\.0\.113\.",
)
BLOCKED_PATHS = (
    r"(^|/)\.env$",
    r"(^|/)\.env\.(?:local|prod|production|secret)s?$",
    r"\.(?:pem|ppk|p12|pfx|keystore|jks)$",
    r"(^|/)id_(?:rsa|ed25519|ecdsa)(?:\.pub)?$",
    r"(^|/)keys\.txt$",
    r"(^|/)local\.properties$",
    r"-ops\.log$",
    r"(^|/)known_hosts$",
    r"(^|/)android/scripts/",
    r"(^|/)android/tools/remote[\w-]*\.sh$",
    r"(^|/)scripts/[\w-]*\.env$",
    # NotesMCP's own secrets, should a config or data folder sit inside a work tree.
    r"(^|/)master\.key(?:\.new)?$",
    r"(^|/)claude-mcp\.json$",
    r"(^|/)codex-ws-token$",
)
ALLOWED_IDENT = re.compile(
    r"(?:@users\.noreply\.github\.com$|^noreply@(?:github|anthropic)\.com$)", re.IGNORECASE
)
NOQA_MARK = "personal-scan: allow"


@dataclass(frozen=True)
class Finding:
    where: str
    rule: str
    text: str

    def render(self) -> str:
        return f"  {self.where}: {self.rule}: {self.text}"


@dataclass(frozen=True)
class Denylist:
    deny: tuple[re.Pattern[str], ...] = ()
    allow: tuple[re.Pattern[str], ...] = ()

    @classmethod
    def parse(cls, text: str) -> Denylist:
        deny: list[re.Pattern[str]] = []
        allow: list[re.Pattern[str]] = []
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("allow:"):
                allow.append(re.compile(line[6:].strip(), re.IGNORECASE))
            else:
                deny.append(re.compile(line, re.IGNORECASE))
        return cls(tuple(deny), tuple(allow))


def git(*args: str, check: bool = True) -> str:
    out = subprocess.run(["git", *args], capture_output=True, check=False)
    if check and out.returncode != 0:
        sys.stderr.write(out.stderr.decode("utf-8", "replace"))
        raise SystemExit(f"personal-scan: git {' '.join(args)} failed")
    return out.stdout.decode("utf-8", "replace")


def denylist_path() -> Path | None:
    env = os.environ.get("PERSONAL_DENYLIST")
    candidates = [Path(env)] if env else []
    common = git("rev-parse", "--git-common-dir", check=False).strip()
    if common:
        candidates.append(Path(common).resolve() / "personal-denylist.txt")
    candidates.append(Path.home() / ".config" / "notesmcp" / "personal-denylist.txt")
    return next((p for p in candidates if p.is_file()), None)


def load_denylist() -> Denylist:
    path = denylist_path()
    return Denylist.parse(path.read_text("utf-8")) if path else Denylist()


def redact(value: str) -> str:
    value = value.strip()
    return value if len(value) <= 6 else f"{value[:3]}...{value[-2:]}"


def ip_allowed(value: str) -> bool:
    if value in ALLOWED_IPS or any(re.match(p, value) for p in ALLOWED_IP_PATTERNS):
        return True
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return True  # not an address (version string, 999.1.1.1)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_unspecified
        or ip.is_multicast
        or ip.is_reserved
    )


def scan_line(text: str, where: str, deny: Denylist) -> Iterator[Finding]:
    """Findings for one line of added text."""
    if NOQA_MARK in text:
        return
    cleaned = text
    for allowed in deny.allow:
        cleaned = allowed.sub(" ", cleaned)
    rules = (*SECRET_RULES, *REMOTE_RULES, *PHONE_RULES, *PATH_RULES)
    for name, pattern in rules:
        for match in re.finditer(pattern, cleaned):
            yield Finding(where, name, redact(match.group(0)))
    probe = KOTLIN_LABEL.sub(" ", cleaned)
    for match in EMAIL_RE.finditer(probe):
        if IP_HOST_RE.search(match.group(0)):
            continue
        if not ALLOWED_EMAIL.search(match.group(0)):
            yield Finding(where, "email-address", redact(match.group(0)))
    for match in IPV4_RE.finditer(cleaned):
        if not ip_allowed(match.group(0)):
            yield Finding(where, "ip-address", match.group(0))
    for pattern in deny.deny:
        for match in pattern.finditer(cleaned):
            yield Finding(where, "personal-denylist", redact(match.group(0)))


def scan_path(path: str) -> Iterator[Finding]:
    for pattern in BLOCKED_PATHS:
        if re.search(pattern, path):
            yield Finding(path, "blocked-file", "this kind of file must stay local")
            return


def exempt(path: str) -> bool:
    return path.startswith(EXEMPT_PREFIXES)


def added_lines(diff: str) -> Iterator[tuple[str, int, str]]:
    """(path, line number, text) for every added line of a unified diff with -U0."""
    path, line = "", 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            target = raw[4:].strip()
            path = "" if target == "/dev/null" else target.removeprefix("b/").strip('"')
        elif raw.startswith("@@"):
            match = re.search(r"\+(\d+)", raw)
            line = int(match.group(1)) if match else 0
        elif raw.startswith("+") and not raw.startswith("+++"):
            yield path, line, raw[1:]
            line += 1


def scan_diff(diff: str, deny: Denylist) -> list[Finding]:
    found: list[Finding] = []
    for path, number, text in added_lines(diff):
        if path and not exempt(path):
            found.extend(scan_line(text, f"{path}:{number}", deny))
    return found


def scan_names(paths: Iterable[str]) -> list[Finding]:
    return [f for p in paths if p and not exempt(p) for f in scan_path(p)]


def scan_identity(label: str, name: str, email: str, deny: Denylist) -> list[Finding]:
    found: list[Finding] = []
    if email and not ALLOWED_IDENT.search(email):
        found.append(Finding(label, "author-email", redact(email)))
    found.extend(scan_line(f"{name} {email}", label, deny) if email else [])
    return found


def scan_message(text: str, label: str, deny: Denylist) -> list[Finding]:
    lines = [ln for ln in text.splitlines() if not ln.startswith("#")]
    return [f for i, ln in enumerate(lines, 1) for f in scan_line(ln, f"{label}:{i}", deny)]


def report(found: list[Finding], what: str) -> int:
    if not found:
        return 0
    sys.stderr.write(f"\npersonal-scan: {len(found)} problem(s) found in {what}:\n")
    for item in found[:60]:
        sys.stderr.write(item.render() + "\n")
    if len(found) > 60:
        sys.stderr.write(f"  ... and {len(found) - 60} more\n")
    sys.stderr.write(
        "\nRemove or replace the values (use example.com, 203.0.113.x, USER ...), add a trailing\n"
        f"'{NOQA_MARK}' comment to a line that is truly a placeholder, or extend the local\n"
        "denylist with an 'allow:' line. Bypass only on purpose: --no-verify.\n"
    )
    return 1


def cmd_staged(deny: Denylist) -> int:
    found = scan_names(git("diff", "--cached", "--name-only", "--diff-filter=ACMR").split("\n"))
    found += scan_diff(git("diff", "--cached", "-U0", "--no-color", "--diff-filter=ACMR"), deny)
    ident_name = git("config", "user.name", check=False).strip()
    ident_mail = (
        os.environ.get("GIT_AUTHOR_EMAIL") or git("config", "user.email", check=False).strip()
    )
    found += scan_identity("git identity", ident_name, ident_mail.strip(), deny)
    return report(found, "the staged changes")


def cmd_message(path: str, deny: Denylist) -> int:
    text = Path(path).read_text("utf-8", errors="replace")
    return report(scan_message(text, "commit message", deny), "the commit message")


def commits_to_check(local: str, remote: str) -> list[str]:
    if remote != ZERO:
        revs = git("rev-list", f"{remote}..{local}", check=False)
        if revs.strip():
            return revs.split()
    return git("rev-list", local, "--not", "--remotes", check=False).split()


def cmd_push(stdin: Iterable[str], deny: Denylist) -> int:
    found: list[Finding] = []
    seen: set[str] = set()
    for line in stdin:
        parts = line.split()
        if len(parts) != 4 or parts[1] == ZERO:
            continue
        for commit in commits_to_check(parts[1], parts[3]):
            if commit in seen:
                continue
            seen.add(commit)
            short = commit[:8]
            meta = git("show", "-s", "--format=%an%n%ae%n%cn%n%ce%n%B", commit).split("\n")
            found += scan_identity(f"{short} author", meta[0], meta[1], deny)
            found += scan_identity(f"{short} committer", meta[2], meta[3], deny)
            found += scan_message("\n".join(meta[4:]), f"{short} message", deny)
            names = git("show", "--name-only", "--format=", "--diff-filter=ACMR", commit)
            found += scan_names(names.split("\n"))
            found += scan_diff(git("show", "-U0", "--no-color", "--format=", commit), deny)
    return report(found, f"{len(seen)} commit(s) about to be pushed")


def cmd_files(paths: Iterable[str], deny: Denylist) -> int:
    found: list[Finding] = []
    for name in paths:
        if exempt(name.replace("\\", "/")):
            continue
        found += scan_path(name.replace("\\", "/"))
        try:
            text = Path(name).read_text("utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            found += scan_line(line, f"{name}:{number}", deny)
    return report(found, "the files")


def cmd_tree(deny: Denylist) -> int:
    root = git("rev-parse", "--show-toplevel").strip()
    names = [n for n in git("ls-files").split("\n") if n]
    os.chdir(root)
    return cmd_files(names, deny)


def main(argv: list[str]) -> int:
    if os.environ.get("SKIP_PERSONAL_SCAN") == "1":
        return 0
    mode = argv[1] if len(argv) > 1 else "staged"
    deny = load_denylist()
    if mode == "staged":
        return cmd_staged(deny)
    if mode == "message" and len(argv) > 2:
        return cmd_message(argv[2], deny)
    if mode == "push":
        return cmd_push(sys.stdin, deny)
    if mode == "files":
        return cmd_files(argv[2:], deny)
    if mode == "tree":
        return cmd_tree(deny)
    sys.stderr.write(__doc__ or "")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
