"""Shared helpers: run the fake runtimes with this interpreter."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

FAKES = Path(__file__).parent / "fakes"


@pytest.fixture(autouse=True)
def _no_real_sign_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The OpenCode runtime shares the person's saved keys; a test never reads a real one."""
    monkeypatch.delenv("OPENCODE_DB", raising=False)  # it can name the real store by itself
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "no-sign-in"))


def fake_program(name: str) -> tuple[str, ...]:
    return (sys.executable, str(FAKES / name))


def pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True, check=False
        ).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True
