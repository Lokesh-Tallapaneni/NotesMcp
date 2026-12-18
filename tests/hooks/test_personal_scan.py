"""The privacy hooks: rules, denylist handling, and real commits and pushes in a temp repo."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

HOOKS = Path(__file__).resolve().parents[2] / ".githooks"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("personal_scan", HOOKS / "personal_scan.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["personal_scan"] = module
    spec.loader.exec_module(module)
    return module


ps = _load()
NO_DENY = ps.Denylist()
FAKE_TOKEN = "gh" + "p_" + "A1b2C3d4" * 5
FAKE_PHONE = "+91 " + "98765" + " " + "43210"


def rules(text: str, deny: object = NO_DENY) -> set[str]:
    return {f.rule for f in ps.scan_line(text, "x:1", deny)}


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        (f"token = '{FAKE_TOKEN}'", "github-token"),
        ("-----BEGIN OPENSSH PRIVATE KEY-----", "private-key"),
        ("key = nmcp_abcd1234." + "x" * 40, "notesmcp-api-key"),
        ("AKIA" + "ABCDEFGHIJKLMNOP", "aws-access-key"),
        ("ssh deploy@build.internal 'make'", "ssh-command"),
        ("scp -r out/ deploy@build.internal:/srv", "scp-command"),
        ("plink -ssh -batch host", "putty-tools"),
        ("run pscp.exe file host:", "putty-tools"),
        ("sshpass -p x ssh host", "sshpass"),
        ("tool -hostkey SHA256:abc", "ssh-hostkey-flag"),
        ("echo pw | sudo -S true", "sudo-stdin"),
        (f"call me on {FAKE_PHONE}", "phone-number-intl"),
        ("mobile: 9876543210", "phone-number-in-mobile"),
        ("device 123456789012345", "imei-like"),
        ("C:/Users/jdoe/Desktop/x", "windows-home-path"),
        ("path /home/jdoe/project/", "unix-home-path"),
        ("owner jane.doe@gmail.com", "email-address"),
        ("host 93.184.216.34 is mine", "ip-address"),
        ("postgresql://user:pw@93.184.216.34:5432/x", "ip-address"),
        ("tailnet 100.100.100.100", "ip-address"),
    ],
)
def test_a_generic_rule_catches_it(text: str, rule: str) -> None:
    assert rule in rules(text)


@pytest.mark.parametrize(
    "text",
    [
        "token = 'ghp_test'",
        "AKIAIOSFODNN7EXAMPLE",
        "import app.DeepLink",
        "see https://example.com/a",
        "mail user@example.com or noreply@github.com",
        "x@users.noreply.github.com",
        "alice@org.com",
        "postgresql://user:pw@127.0.0.1:5432/x",
        "mailto:a@b.c",
        "https://unpkg.com/htmx.org@1.9.10/dist/htmx.min.js",
        "postgresql://user:pw@db.host1:5432/x",
        "return@launch and this@Activity",
        "@pytest.mark.asyncio",
        "ssh is a protocol, see the docs",
        "host 10.0.0.5 and 192.168.1.10 and 127.0.0.1",
        "docs 203.0.113.10 198.51.100.7 192.0.2.4",
        "dns 8.8.8.8 and 9.9.9.9 and 1.2.3.4",
        "tailnet placeholder 100.64.0.5",
        "version 1.2.3.4.5 and 21.0.0",
        "timestamp 1731234567 and 1731234567890",
        "C:/Users/USER/project and C:\\Users\\USER\\x",
        "/home/runner/work/x/ and /home/user/x/",
        "plain prose with no details at all",
    ],
)
def test_ordinary_text_is_not_flagged(text: str) -> None:
    assert rules(text) == set()


def test_a_trailing_marker_allows_a_placeholder_line() -> None:
    assert rules("host 93.184.216.34  # personal-scan: allow") == set()


def test_the_denylist_catches_personal_values_and_honours_allow_lines() -> None:
    deny = ps.Denylist.parse(
        "# comment\n\njane\\.doe@gmail\\.com\n\\bjane\\b\nallow:Jane-Doe-Dev\n"
    )
    assert "personal-denylist" in rules("mail Jane.Doe@gmail.com", deny)
    assert "personal-denylist" in rules("thanks Jane", deny)
    assert rules("github.com/Jane-Doe-Dev/repo", deny) == set()
    assert rules("nothing here", deny) == set()


def test_an_empty_denylist_text_parses_to_nothing() -> None:
    assert ps.Denylist.parse("\n# only comments\n") == ps.Denylist()


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        "deploy/.env.production",
        "keys.txt",
        "server/id_rsa",
        "certs/site.pem",
        "android/local.properties",
        "android/scripts/anything.env",
        "android/tools/remote-check.sh",
        "logs/build-ops.log",
        "master.key",
        "dev-data/master.key.new",
        "dev-data/agents/a1/c1/claude-mcp.json",
        "dev-data/agents/a1/c1/codex-ws-token",
    ],
)
def test_credential_style_file_names_are_blocked(path: str) -> None:
    assert [f.rule for f in ps.scan_path(path)] == ["blocked-file"]


@pytest.mark.parametrize(
    "path",
    [
        ".env.example",
        "src/a.py",
        "android/tools/phone.sh",
        "src/notesmcp/agents/messaging.py",
        "src/notesmcp/credentials/master_key.py",
    ],
)
def test_ordinary_file_names_pass(path: str) -> None:
    assert list(ps.scan_path(path)) == []


def test_added_lines_carry_the_file_and_line_number() -> None:
    diff = (
        "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1,0 +5,2 @@\n+first\n+second\n"
        "@@ -9 +20 @@\n-old\n+new\n--- a/gone\n+++ /dev/null\n"
    )
    assert list(ps.added_lines(diff)) == [
        ("a.txt", 5, "first"),
        ("a.txt", 6, "second"),
        ("a.txt", 20, "new"),
    ]


def test_scan_diff_skips_the_hook_files_themselves() -> None:
    body = "+++ b/{p}\n@@ -0,0 +1 @@\n+ssh root@203.0.113.9\n"
    assert ps.scan_diff(body.format(p=".githooks/x"), NO_DENY) == []
    assert ps.scan_diff(body.format(p="tests/hooks/x.py"), NO_DENY) == []
    assert ps.scan_diff(body.format(p="docs/x.md"), NO_DENY) != []


@pytest.mark.parametrize(
    ("email", "bad"),
    [
        ("1234+me@users.noreply.github.com", False),
        ("noreply@github.com", False),
        ("noreply@anthropic.com", False),
        ("me@gmail.com", True),
        ("me@company.example.org", True),
    ],
)
def test_only_noreply_author_addresses_are_accepted(email: str, bad: bool) -> None:
    found = ps.scan_identity("author", "Some Name", email, NO_DENY)
    assert bool(found) is bad


def test_a_commit_message_is_scanned_line_by_line() -> None:
    clean = ps.scan_message("fix: thing\n\n# comment line\nmore", "msg", NO_DENY)
    bad = ps.scan_message("fix\n\ncall 93.184.216.34", "msg", NO_DENY)
    assert clean == []
    assert [f.rule for f in bad] == ["ip-address"]


@pytest.mark.skipif(
    shutil.which("git") is None or shutil.which("sh") is None, reason="needs git+sh"
)
class TestInGit:
    @pytest.fixture
    def repo(self, tmp_path: Path) -> Path:
        deny = tmp_path / "deny.txt"
        deny.write_text("jane\\.doe@gmail\\.com\n\\bjane\\b\nallow:Jane-Doe-Dev\n", "utf-8")
        self.env = {
            **os.environ,
            "PERSONAL_DENYLIST": str(deny),
            "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "ALLOW_PUSH_TO_MAIN": "1",  # these tests cover the privacy scan, not the branch rule
        }
        repo = tmp_path / "work"
        remote = tmp_path / "remote.git"
        self.git(tmp_path, "init", "-q", "--bare", str(remote))
        self.git(tmp_path, "init", "-q", "-b", "main", str(repo))
        self.git(repo, "config", "user.name", "Test")
        self.git(repo, "config", "user.email", "1+test@users.noreply.github.com")
        self.git(repo, "remote", "add", "origin", str(remote))
        hooks = repo / ".git" / "hooks"
        for name in ("pre-commit", "commit-msg", "pre-push", "personal_scan.py"):
            shutil.copy(HOOKS / name, hooks / name)
        return repo

    def git(self, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True, check=False
        )

    def commit(
        self, repo: Path, name: str, text: str, *extra: str
    ) -> subprocess.CompletedProcess[str]:
        (repo / name).write_text(text, "utf-8")
        self.git(repo, "add", name)
        return self.git(repo, "commit", "-q", "-m", "change", *extra)

    def test_a_clean_commit_goes_through(self, repo: Path) -> None:
        assert self.commit(repo, "a.txt", "nothing personal\n").returncode == 0

    def test_a_personal_value_blocks_the_commit(self, repo: Path) -> None:
        result = self.commit(repo, "a.txt", "contact Jane.Doe@gmail.com\n")
        assert result.returncode != 0
        assert "personal-denylist" in result.stderr
        assert self.git(repo, "rev-parse", "--verify", "-q", "HEAD").returncode != 0

    def test_a_generic_rule_blocks_the_commit(self, repo: Path) -> None:
        assert self.commit(repo, "a.txt", "ssh root@build.internal\n").returncode != 0

    def test_a_credential_file_name_blocks_the_commit(self, repo: Path) -> None:
        assert self.commit(repo, "keys.txt", "harmless\n").returncode != 0

    def test_a_personal_commit_message_is_blocked(self, repo: Path) -> None:
        (repo / "a.txt").write_text("ok\n", "utf-8")
        self.git(repo, "add", "a.txt")
        result = self.git(repo, "commit", "-q", "-m", "for Jane")
        assert result.returncode != 0

    def test_a_personal_author_email_is_blocked(self, repo: Path) -> None:
        self.git(repo, "config", "user.email", "me@gmail.com")
        assert self.commit(repo, "a.txt", "ok\n").returncode != 0

    def test_no_verify_is_the_deliberate_bypass(self, repo: Path) -> None:
        assert (
            self.commit(repo, "a.txt", "ssh root@build.internal\n", "--no-verify").returncode == 0
        )

    def test_the_push_hook_catches_what_a_bypassed_commit_let_through(self, repo: Path) -> None:
        self.commit(repo, "a.txt", "contact Jane.Doe@gmail.com\n", "--no-verify")
        result = self.git(repo, "push", "-q", "origin", "main")
        assert result.returncode != 0
        assert "pre-push" in result.stderr or "personal-scan" in result.stderr
        assert self.git(repo, "ls-remote", "--heads", "origin").stdout.strip() == ""

    def test_a_clean_history_pushes(self, repo: Path) -> None:
        self.commit(repo, "a.txt", "nothing personal\n")
        assert self.git(repo, "push", "-q", "origin", "main").returncode == 0
        assert "refs/heads/main" in self.git(repo, "ls-remote", "--heads", "origin").stdout

    def test_only_new_commits_are_checked_on_a_later_push(self, repo: Path) -> None:
        self.commit(repo, "a.txt", "nothing personal\n")
        assert self.git(repo, "push", "-q", "origin", "main").returncode == 0
        self.commit(repo, "b.txt", "also fine\n")
        assert self.git(repo, "push", "-q", "origin", "main").returncode == 0

    def test_skip_environment_variable_disables_the_hooks(self, repo: Path) -> None:
        self.env["SKIP_PERSONAL_SCAN"] = "1"
        assert self.commit(repo, "a.txt", "ssh root@build.internal\n").returncode == 0

    def test_tree_mode_audits_tracked_files(self, repo: Path) -> None:
        self.commit(repo, "a.txt", "nothing personal\n")
        (repo / "b.txt").write_text("host 93.184.216.34\n", "utf-8")
        self.git(repo, "add", "b.txt")
        result = subprocess.run(
            [sys.executable, str(HOOKS / "personal_scan.py"), "tree"],
            cwd=repo,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 1
        assert "b.txt:1" in result.stderr
