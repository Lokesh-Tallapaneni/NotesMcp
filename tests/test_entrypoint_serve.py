"""``serve_web`` is the web server the CLI and the desktop app share: it says which port it bound
and stops cleanly when asked."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from notesmcp.config import Settings
from notesmcp.desktop.ports import next_free_port
from notesmcp.entrypoint import serve_web


async def test_serve_web_reports_the_bound_port_and_stops_on_the_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "serve-web-test-key")
    port = next_free_port("127.0.0.1", 18765)
    settings = Settings(sqlite_path=tmp_path / "notes.db", web_port=port)
    ready: list[int] = []
    stop = asyncio.Event()
    serving = asyncio.create_task(serve_web(settings, on_ready=ready.append, stop=stop))
    for _ in range(400):
        if ready or serving.done():
            break
        await asyncio.sleep(0.05)
    assert ready == [port]
    async with httpx.AsyncClient() as http:
        assert (await http.get(f"http://127.0.0.1:{port}/healthz")).status_code == 200
    stop.set()
    await asyncio.wait_for(serving, timeout=15)
    async with httpx.AsyncClient() as http:
        with pytest.raises(httpx.ConnectError):
            await http.get(f"http://127.0.0.1:{port}/healthz")


async def test_internet_mode_opens_the_public_listener_where_nobody_is_local(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "serve-web-test-key")
    monkeypatch.delenv("NOTESMCP_WEB_HOST", raising=False)
    port = next_free_port("127.0.0.1", 18865)
    public = next_free_port("127.0.0.1", port + 1)
    settings = Settings(
        sqlite_path=tmp_path / "notes.db",
        web_port=port,
        public_port=public,
        access_mode="internet",
        internet_via="tunnel",
        public_url="https://notes.example.com",
    )
    ready: list[int] = []
    stop = asyncio.Event()
    serving = asyncio.create_task(serve_web(settings, on_ready=ready.append, stop=stop))
    for _ in range(400):
        if ready or serving.done():
            break
        await asyncio.sleep(0.05)
    assert ready == [port]
    async with httpx.AsyncClient() as http:
        assert (await http.get(f"http://127.0.0.1:{port}/api/v1/projects")).status_code == 200
        refused = await http.get(f"http://127.0.0.1:{public}/api/v1/projects")
        assert refused.status_code == 401
        assert (await http.get(f"http://127.0.0.1:{public}/healthz")).status_code == 200
    stop.set()
    await asyncio.wait_for(serving, timeout=15)
    async with httpx.AsyncClient() as http:
        for p in (port, public):
            with pytest.raises(httpx.ConnectError):
                await http.get(f"http://127.0.0.1:{p}/healthz")


async def test_other_modes_open_no_public_listener(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "serve-web-test-key")
    port = next_free_port("127.0.0.1", 18965)
    public = next_free_port("127.0.0.1", port + 1)
    settings = Settings(sqlite_path=tmp_path / "notes.db", web_port=port, public_port=public)
    ready: list[int] = []
    stop = asyncio.Event()
    serving = asyncio.create_task(serve_web(settings, on_ready=ready.append, stop=stop))
    for _ in range(400):
        if ready or serving.done():
            break
        await asyncio.sleep(0.05)
    async with httpx.AsyncClient() as http:
        with pytest.raises(httpx.ConnectError):
            await http.get(f"http://127.0.0.1:{public}/healthz")
    stop.set()
    await asyncio.wait_for(serving, timeout=15)


async def test_a_taken_public_port_stops_the_start_with_a_clear_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket

    from notesmcp.core.errors import ConfigError

    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "serve-web-test-key")
    monkeypatch.delenv("NOTESMCP_WEB_HOST", raising=False)
    port = next_free_port("127.0.0.1", 19065)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        public = taken.getsockname()[1]
        settings = Settings(
            sqlite_path=tmp_path / "notes.db",
            web_port=port,
            public_port=public,
            access_mode="internet",
            internet_via="tunnel",
            public_url="https://notes.example.com",
        )
        with pytest.raises(ConfigError, match=f"port {public} for internet access is in use"):
            await asyncio.wait_for(serve_web(settings), timeout=30)


async def test_the_cache_closes_even_when_stopping_the_agents_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing step before the cache close skipped it, and the cache's non-daemon SQLite
    threads then kept the process alive (test_bind_failure's rare hang)."""
    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.core.errors import AdapterError

    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "serve-web-test-key")
    closed: list[bool] = []
    real_close = UnifiedCache.close

    async def stop_fails(self: Supervisor) -> None:
        raise AdapterError(backend="unified_cache", message="could not complete this request")

    async def close(self: UnifiedCache) -> None:
        closed.append(True)
        await real_close(self)

    monkeypatch.setattr(Supervisor, "stop", stop_fails)
    monkeypatch.setattr(UnifiedCache, "close", close)
    port = next_free_port("127.0.0.1", 22765)  # clear of the bridge tests (19165 + 50 per worker)
    settings = Settings(sqlite_path=tmp_path / "notes.db", web_port=port)
    ready: list[int] = []
    stop = asyncio.Event()
    serving = asyncio.create_task(serve_web(settings, on_ready=ready.append, stop=stop))
    for _ in range(400):
        if ready or serving.done():
            break
        await asyncio.sleep(0.05)
    stop.set()
    with pytest.raises(AdapterError):
        await asyncio.wait_for(serving, timeout=15)
    assert closed == [True]


async def test_a_server_whose_replacement_left_stops_to_be_started_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After handing its database over, a server never takes it back: when the replacement leaves
    without it, serving ends with an error, so the host starts it again with the current state."""
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.core.errors import ConfigError

    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "serve-web-test-key")

    async def left_soon(self: UnifiedCache) -> None:
        await asyncio.sleep(0.5)

    monkeypatch.setattr(UnifiedCache, "wait_until_abandoned", left_soon)
    port = next_free_port("127.0.0.1", 19365)
    settings = Settings(sqlite_path=tmp_path / "notes.db", web_port=port)
    with pytest.raises(ConfigError, match="does not take it back"):
        await asyncio.wait_for(serve_web(settings), timeout=30)
