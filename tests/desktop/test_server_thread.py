"""The desktop app runs the web server on a background thread and stops it cleanly."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.desktop.ports import next_free_port
from notesmcp.desktop.server_thread import ServerThread


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "server-thread-test-key")
    port = next_free_port("127.0.0.1", 19765)
    return Settings(sqlite_path=tmp_path / "notes.db", web_port=port)


def test_the_server_thread_starts_answers_and_stops(settings: Settings) -> None:
    seen: list[object] = []
    server = ServerThread(settings, configure_app=seen.append)
    port = server.start()
    assert port == settings.web_port and server.url == f"http://127.0.0.1:{port}"
    assert httpx.get(f"{server.url}/healthz").status_code == 200
    assert len(seen) == 1, "the app is handed over before it serves"
    server.stop()
    with pytest.raises(httpx.ConnectError):
        httpx.get(f"{server.url}/healthz")


def test_a_server_that_cannot_start_says_why(settings: Settings) -> None:
    refused = settings.model_copy(update={"web_host": "0.0.0.0"})  # no key minted yet
    with pytest.raises(ConfigError, match="no API key"):
        ServerThread(refused).start()
