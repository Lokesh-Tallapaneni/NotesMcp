"""A busy port must make `notesmcp --web` exit instead of hanging."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest


def _env(tmp_path: Path, port: int) -> dict[str, str]:
    env = {
        **os.environ,
        "NOTESMCP_WEB_HOST": "127.0.0.1",
        "NOTESMCP_WEB_PORT": str(port),
        "NOTESMCP_SQLITE_PATH": str(tmp_path / "notes.db"),
        "NOTESMCP_MASTER_KEY": "test-key",
        "NOTESMCP_SOURCES": "local",
    }
    env.pop("NOTESMCP_ALLOW_UNAUTHENTICATED_API", None)
    return env


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_busy_port_exits_non_zero_instead_of_hanging(tmp_path: Path) -> None:
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        port = blocker.getsockname()[1]
        done = subprocess.run(
            [sys.executable, "-m", "notesmcp.entrypoint", "--web"],
            env=_env(tmp_path, port),
            capture_output=True,
            text=True,
            timeout=60,
        )
    assert done.returncode != 0
    assert "Traceback" not in done.stderr


def test_free_port_serves_then_stops_cleanly(tmp_path: Path) -> None:
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "notesmcp.entrypoint", "--web"],
        env=_env(tmp_path, port),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 40
        status = None
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as r:
                    status = r.status
                    break
            except OSError:
                time.sleep(0.5)
        assert status == 200
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            pytest.fail("server did not stop after terminate")
