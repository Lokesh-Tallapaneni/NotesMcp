"""``--serve`` under systemd or Docker: SIGTERM stops it cleanly (cache closed, lock released)."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM is how POSIX stops it")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_sigterm_closes_the_database_and_releases_the_lock(tmp_path: Path) -> None:
    data = tmp_path / "data"
    env = {
        **os.environ,
        "NOTESMCP_SQLITE_PATH": str(data / "notes.db"),
        "NOTESMCP_CONFIG_DIR": str(tmp_path / "config"),
        "NOTESMCP_MASTER_KEY": "k",
        "NOTESMCP_WEB_PORT": str(_free_port()),
        "NOTESMCP_SOURCES": "local",
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "notesmcp.desktop.app_main", "--serve"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 60
        while not (data / "runtime.json").exists():
            assert proc.poll() is None, proc.stderr.read().decode() if proc.stderr else ""
            assert time.monotonic() < deadline, "the server never started"
            time.sleep(0.1)
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=30) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
    assert not (data / "runtime.json").exists(), "the lock was released"
    # A closed SQLite database checkpoints and removes its write-ahead log.
    assert not (data / "notes.db-wal").exists()
