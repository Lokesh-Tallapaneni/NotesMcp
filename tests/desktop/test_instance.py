"""One desktop app per user: a second launch hands over to the running one and exits."""

from __future__ import annotations

import json
import stat
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from veloce import TestClient

from notesmcp.desktop.instance import InstanceLock, hand_over
from tests.web.conftest import client  # noqa: F401


def test_only_one_lock_is_granted(tmp_path: Path) -> None:
    first = InstanceLock.acquire(tmp_path)
    assert first is not None
    assert InstanceLock.acquire(tmp_path) is None
    first.release()
    again = InstanceLock.acquire(tmp_path)
    assert again is not None
    again.release()


def test_nobody_running_means_no_hand_over(tmp_path: Path) -> None:
    assert hand_over(tmp_path, wait_secs=0.5) is False


def test_a_second_launch_during_startup_waits_then_hands_over(tmp_path: Path) -> None:
    running = InstanceLock.acquire(tmp_path)
    assert running is not None
    asked: list[httpx.Request] = []

    def show(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(204)

    # The first app is still starting: the lock is held but its port is not written yet.
    threading.Timer(0.3, lambda: running.write_runtime(port=40123, token="t0k")).start()
    started = time.monotonic()
    assert hand_over(tmp_path, wait_secs=5, transport=httpx.MockTransport(show)) is True
    assert time.monotonic() - started >= 0.25
    (request,) = asked
    assert str(request.url) == "http://127.0.0.1:40123/desktop/show"
    assert request.headers["X-NotesMCP-Desktop"] == "t0k"
    running.release()
    assert not (tmp_path / "runtime.json").exists()


def test_the_runtime_file_names_the_port_and_pid(tmp_path: Path) -> None:
    lock = InstanceLock.acquire(tmp_path)
    assert lock is not None
    lock.write_runtime(port=8765, token="abc")
    written = json.loads((tmp_path / "runtime.json").read_text(encoding="utf-8"))
    assert written["port"] == 8765 and written["token"] == "abc" and written["pid"] > 0
    lock.release()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_the_runtime_file_is_readable_by_its_owner_only(tmp_path: Path) -> None:
    """It holds the desktop token that controls the app (S9-10)."""
    lock = InstanceLock.acquire(tmp_path)
    assert lock is not None
    lock.write_runtime(port=8765, token="abc")
    assert stat.S_IMODE((tmp_path / "runtime.json").stat().st_mode) == 0o600
    lock.release()


@pytest.mark.parametrize("path", ["/desktop/show", "/desktop/quit"])
def test_the_desktop_routes_need_the_running_apps_token(
    client: TestClient,  # noqa: F811
    path: str,
) -> None:
    calls: list[str] = []
    client.app.state.desktop_token = "s3cret"
    client.app.state.desktop_show = lambda: calls.append("show")
    client.app.state.desktop_quit = lambda: calls.append("quit")
    assert client.post(path).status_code == 403
    assert client.post(path, headers={"X-NotesMCP-Desktop": "wrong"}).status_code == 403
    assert client.post(path, headers={"X-NotesMCP-Desktop": "s3cret"}).status_code == 204
    assert calls == [path.rsplit("/", 1)[-1]]


def test_the_desktop_routes_are_refused_when_not_running_as_the_desktop_app(
    client: TestClient,  # noqa: F811
) -> None:
    answer = client.post("/desktop/show", headers={"X-NotesMCP-Desktop": "x"})
    assert answer.status_code == 404
