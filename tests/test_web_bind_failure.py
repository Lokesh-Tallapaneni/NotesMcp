"""`notesmcp --web` must exit when its port is taken instead of hanging on the SQLite worker."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

START_TIMEOUT = 45


def _free_port() -> int:
    with closing(socket.socket()) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _env(tmp_path: Path, port: int) -> dict[str, str]:
    return {
        **os.environ,
        "NOTESMCP_SQLITE_PATH": str(tmp_path / "notes.db"),
        "NOTESMCP_MASTER_KEY": "test-master-key",
        "NOTESMCP_SOURCES": "local",
        "NOTESMCP_WEB_PORT": str(port),
    }


def _launch(tmp_path: Path, port: int) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, "-c", "from notesmcp.entrypoint import main; main(['--web'])"],
        env=_env(tmp_path, port),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


@contextmanager
def _port_held() -> Iterator[int]:
    holder = socket.socket()
    exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
    if exclusive is not None:
        holder.setsockopt(socket.SOL_SOCKET, exclusive, 1)
    holder.bind(("127.0.0.1", 0))
    holder.listen()
    try:
        yield int(holder.getsockname()[1])
    finally:
        holder.close()


def test_a_taken_port_ends_the_process(tmp_path: Path) -> None:
    with _port_held() as port:
        proc = _launch(tmp_path, port)
        try:
            output, _ = proc.communicate(timeout=START_TIMEOUT)
        except subprocess.TimeoutExpired:
            proc.kill()
            pytest.fail("notesmcp --web hung after the port bind failed")
    assert b"bind" in output.lower()


def test_a_free_port_serves_until_stopped(tmp_path: Path) -> None:
    port = _free_port()
    proc = _launch(tmp_path, port)
    try:
        deadline = time.monotonic() + START_TIMEOUT
        status = None
        while time.monotonic() < deadline and status is None:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as r:
                    status = r.status
            except OSError:
                time.sleep(0.5)
        assert status == 200
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait(timeout=15)
