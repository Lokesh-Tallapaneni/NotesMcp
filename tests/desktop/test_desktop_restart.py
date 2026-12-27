"""The desktop app restarts its server to apply a saved choice, and falls back when it cannot."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from notesmcp.config import Settings
from notesmcp.config_file import update_config_toml
from notesmcp.desktop import shell
from notesmcp.desktop.instance import InstanceLock
from notesmcp.desktop.ports import next_free_port
from notesmcp.desktop.shell import DesktopApp


@pytest.fixture
def desktop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config_toml: None
) -> Iterator[DesktopApp]:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "data" / "notes.db"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "restart-test-key")
    monkeypatch.delenv("NOTESMCP_WEB_HOST", raising=False)
    monkeypatch.delenv("NOTESMCP_WEB_PORT", raising=False)
    update_config_toml({"web_port": next_free_port("127.0.0.1", 20765)})
    lock = InstanceLock.acquire(tmp_path / "data")
    assert lock is not None
    app = DesktopApp(lock, Settings(), background=True)
    app.start()
    yield app
    app.server.stop()
    lock.release()


def _runtime(tmp_path: Path) -> dict[str, object]:
    return json.loads((tmp_path / "data" / "runtime.json").read_text(encoding="utf-8"))


def test_a_restart_applies_the_saved_settings(desktop: DesktopApp, tmp_path: Path) -> None:
    old = desktop.server.url
    moved = next_free_port("127.0.0.1", 21765)
    update_config_toml({"web_port": moved})
    desktop.restart()
    assert desktop.server.url == f"http://127.0.0.1:{moved}"
    assert httpx.get(f"{desktop.server.url}/healthz").status_code == 200
    assert _runtime(tmp_path)["port"] == moved
    with pytest.raises(httpx.ConnectError):
        httpx.get(f"{old}/healthz")


def test_a_choice_that_cannot_start_goes_back_to_the_last_one(
    desktop: DesktopApp, tmp_path: Path
) -> None:
    before = desktop.server.url
    update_config_toml({"web_host": "0.0.0.0"})  # no API key yet: refused before it listens
    desktop.restart()
    assert desktop.server.url == before
    assert httpx.get(f"{before}/healthz").status_code == 200


def test_the_first_window_opens_setup_until_a_password_is_set(desktop: DesktopApp) -> None:
    assert desktop.first_path().startswith("/setup?token=")


def test_an_uninstall_says_which_private_files_it_could_not_delete(
    desktop: DesktopApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    happened: list[Any] = []

    class Window:
        def show(self) -> None: ...

        def destroy(self) -> None:
            happened.append("gone")

        def create_confirmation_dialog(self, title: str, message: str) -> bool:
            happened.append(message)
            return True

    left = [Path(f"agent-{n}") for n in range(12)]
    monkeypatch.setattr(shell.uninstall, "delete_data", lambda settings: left)
    monkeypatch.setattr(
        shell.uninstall, "start_system_uninstaller", lambda: happened.append("program")
    )
    desktop._window = Window()
    desktop.uninstall(delete_data=True)
    message, *after = happened
    assert "agent-0" in message and "and 2 more" in message
    assert after == ["program", "gone"]
    listed = Path(message.rpartition("the whole list is in ")[2])
    assert listed.read_text(encoding="utf-8").splitlines() == [str(p) for p in left]
    listed.unlink()
