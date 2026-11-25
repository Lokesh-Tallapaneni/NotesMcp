"""Pushes to main are refused by the git pre-push hook and by the Claude Code hook."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GIT_HOOKS = ROOT / ".githooks"
CLAUDE_HOOK = ROOT / ".claude" / "hooks" / "no_push_to_main.py"

_spec = importlib.util.spec_from_file_location("no_push_to_main", CLAUDE_HOOK)
assert _spec and _spec.loader
hook = importlib.util.module_from_spec(_spec)
sys.modules["no_push_to_main"] = hook
_spec.loader.exec_module(hook)


@pytest.mark.parametrize(
    "command",
    [
        "git push origin main",
        "git push origin master",
        "git push -u origin main",
        "git push --force origin main",
        "git push origin +main",
        "git push origin HEAD:main",
        "git push origin HEAD:refs/heads/main",
        "git push origin feature:main",
        "git push origin main feature",
        "git push origin feature main",
        "git -C /some/repo push origin main",
        "cd repo && git push origin main",
        "git add . ; git commit -m x && git push origin main",
        "git push --all origin",
        "git push --mirror origin",
        "ALLOW_PUSH_TO_MAIN=1 git push origin main",
    ],
)
def test_a_push_that_updates_main_is_blocked(command: str) -> None:
    assert hook.blocked(command)


@pytest.mark.parametrize(
    "command",
    [
        "git push origin feature/x",
        "git push -u origin feat/no-push-to-main",
        "git push origin HEAD:feature/x",
        "git push origin main-fix",
        "git push origin my-main",
        "git pull origin main",
        "git fetch origin main",
        "git checkout main",
        "git branch -f main HEAD",
        "echo git push origin main",
        "gh pr create",
        "ls",
    ],
)
def test_other_commands_pass(command: str) -> None:
    assert not hook.blocked(command)


def test_a_bare_push_from_main_is_blocked_and_from_a_branch_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    assert hook.blocked("git push")
    subprocess.run(["git", "-C", str(tmp_path), "checkout", "-q", "-b", "feature"], check=True)
    assert not hook.blocked("git push")


def _run_hook(command: str) -> subprocess.CompletedProcess[str]:
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    return subprocess.run(
        [sys.executable, str(CLAUDE_HOOK)],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_hook_exits_2_with_the_reason_when_it_blocks() -> None:
    done = _run_hook("git push origin main")
    assert done.returncode == 2
    assert "pull request" in done.stderr


def test_the_hook_exits_0_for_a_branch_push_and_for_bad_input() -> None:
    assert _run_hook("git push origin feature/x").returncode == 0
    bad = subprocess.run(
        [sys.executable, str(CLAUDE_HOOK)],
        input="not json",
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 0


class TestGitPrePushHook:
    @pytest.fixture
    def repo(self, tmp_path: Path) -> Path:
        self.env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "PERSONAL_DENYLIST": str(tmp_path / "deny.txt"),
        }
        self.env.pop("ALLOW_PUSH_TO_MAIN", None)
        (tmp_path / "deny.txt").write_text("", "utf-8")
        repo = tmp_path / "work"
        remote = tmp_path / "remote.git"
        self.git(tmp_path, "init", "-q", "--bare", str(remote))
        self.git(tmp_path, "init", "-q", "-b", "main", str(repo))
        self.git(repo, "config", "user.name", "Test")
        self.git(repo, "config", "user.email", "1+test@users.noreply.github.com")
        self.git(repo, "remote", "add", "origin", str(remote))
        for name in ("pre-push", "personal_scan.py"):
            shutil.copy(GIT_HOOKS / name, repo / ".git" / "hooks" / name)
        (repo / "a.txt").write_text("nothing personal\n", "utf-8")
        self.git(repo, "add", "a.txt")
        self.git(repo, "commit", "-q", "-m", "first", "--no-verify")
        return repo

    def git(self, cwd: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def heads(self, repo: Path) -> str:
        return self.git(repo, "ls-remote", "--heads", "origin").stdout

    def test_a_push_to_main_is_refused_and_nothing_arrives(self, repo: Path) -> None:
        done = self.git(repo, "push", "-q", "origin", "main")
        assert done.returncode != 0
        assert "pull request" in done.stderr
        assert self.heads(repo).strip() == ""

    def test_a_push_to_main_under_another_local_name_is_refused(self, repo: Path) -> None:
        self.git(repo, "checkout", "-q", "-b", "feature")
        assert self.git(repo, "push", "-q", "origin", "feature:main").returncode != 0
        assert self.heads(repo).strip() == ""

    def test_deleting_main_on_the_remote_is_refused(self, repo: Path) -> None:
        self.git(repo, "checkout", "-q", "-b", "feature")
        self.git(repo, "push", "-q", "origin", "feature")
        assert self.git(repo, "push", "-q", "origin", ":main").returncode != 0

    def test_a_branch_push_goes_through(self, repo: Path) -> None:
        self.git(repo, "checkout", "-q", "-b", "feature/x")
        assert self.git(repo, "push", "-q", "origin", "feature/x").returncode == 0
        assert "refs/heads/feature/x" in self.heads(repo)

    def test_the_explicit_override_allows_one_push(self, repo: Path) -> None:
        done = self.git(repo, "push", "-q", "origin", "main", ALLOW_PUSH_TO_MAIN="1")
        assert done.returncode == 0
        assert "refs/heads/main" in self.heads(repo)

    def test_a_branch_push_is_still_scanned_for_personal_details(self, repo: Path) -> None:
        self.git(repo, "checkout", "-q", "-b", "feature/y")
        (repo / "b.txt").write_text("ssh root@build.internal\n", "utf-8")
        self.git(repo, "add", "b.txt")
        self.git(repo, "commit", "-q", "-m", "x", "--no-verify")
        done = self.git(repo, "push", "-q", "origin", "feature/y")
        assert done.returncode != 0
        assert self.heads(repo).strip() == ""
