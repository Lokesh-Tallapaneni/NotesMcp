"""``--mcp-bridge``: a stdio MCP client talks to the running app through it."""

from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from notesmcp.config import Settings
from notesmcp.desktop.bridge import plain_text_key_refusal, run_bridge
from notesmcp.desktop.ports import next_free_port
from notesmcp.entrypoint import serve_web

INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "bridge-test", "version": "1"},
    },
}
INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}
LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}


def _stdin(*messages: dict[str, Any]) -> io.StringIO:
    return io.StringIO("".join(json.dumps(m) + "\n" for m in messages))


def _answers(out: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]


# Each xdist worker scans its own 50 ports (servers from the first, a public listener from +25):
# two workers scanning one range could pick the same free port, and a "nothing is running" test
# would then find the other worker's server on it.
_PORT_BASE = 19165 + 50 * int(os.environ.get("PYTEST_XDIST_WORKER", "gw0").removeprefix("gw"))


@pytest.fixture
def server_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Settings]:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "data" / "notes.db"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "bridge-test-key")
    monkeypatch.delenv("NOTESMCP_WEB_HOST", raising=False)
    (tmp_path / "data").mkdir()

    def settings(**extra: Any) -> Settings:
        port = next_free_port("127.0.0.1", _PORT_BASE)
        monkeypatch.setenv("NOTESMCP_WEB_PORT", str(port))
        return Settings(**extra)

    return settings


async def _serve(settings: Settings) -> AsyncIterator[asyncio.Event]:
    ready: list[int] = []
    stop = asyncio.Event()
    serving = asyncio.create_task(serve_web(settings, on_ready=ready.append, stop=stop))
    for _ in range(400):
        if ready or serving.done():
            break
        await asyncio.sleep(0.05)
    assert ready, "the server never started"
    yield stop
    stop.set()
    await asyncio.wait_for(serving, timeout=15)


async def test_initialize_and_tools_list_round_trip_through_the_bridge(
    server_env: Callable[..., Settings],
) -> None:
    async for _stop in _serve(server_env()):
        out = io.StringIO()
        code = await run_bridge(
            url=None, key=None, stdin=_stdin(INIT, INITIALIZED, LIST), stdout=out
        )
        assert code == 0
        answers = _answers(out)
        assert [a["id"] for a in answers] == [1, 2], "a notification gets no answer"
        assert answers[0]["result"]["serverInfo"]["name"]
        assert len(answers[1]["result"]["tools"]) > 10


async def test_a_remote_without_a_key_is_a_json_rpc_error_and_exit_1(
    server_env: Callable[..., Settings],
) -> None:
    public = next_free_port("127.0.0.1", _PORT_BASE + 25)
    settings = server_env(
        access_mode="internet",
        internet_via="tunnel",
        public_url="https://notes.example.com",
        public_port=public,
    )
    async for _stop in _serve(settings):
        out = io.StringIO()
        code = await run_bridge(
            url=f"http://127.0.0.1:{public}", key=None, stdin=_stdin(INIT, LIST), stdout=out
        )
        assert code == 1
        (answer,) = _answers(out)
        assert answer["id"] == 1 and answer["error"]["code"] == -32001
        assert "401" in answer["error"]["message"]


async def test_the_bridge_starts_the_app_when_it_is_not_running(
    server_env: Callable[..., Settings],
) -> None:
    settings = server_env()
    started: list[asyncio.Task[None]] = []
    stop = asyncio.Event()

    def launch() -> None:
        started.append(asyncio.ensure_future(serve_web(settings, stop=stop)))

    out = io.StringIO()
    code = await run_bridge(
        url=None, key=None, stdin=_stdin(INIT, INITIALIZED, LIST), stdout=out, launch=launch
    )
    try:
        assert code == 0 and len(started) == 1
        assert [a["id"] for a in _answers(out)] == [1, 2]
    finally:
        stop.set()
        await asyncio.wait_for(started[0], timeout=15)


async def test_when_the_app_cannot_be_started_it_says_so_and_exits_1(
    server_env: Callable[..., Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    server_env()
    out = io.StringIO()
    code = await run_bridge(
        url=None, key=None, stdin=_stdin(INIT), stdout=out, launch=lambda: None, start_timeout=1
    )
    assert code == 1 and out.getvalue() == ""
    assert "NotesMCP is not running and did not start" in capsys.readouterr().err


async def test_a_line_that_is_not_json_is_a_parse_error_and_the_bridge_goes_on(
    server_env: Callable[..., Settings],
) -> None:
    async for _stop in _serve(server_env()):
        out = io.StringIO()
        stdin = io.StringIO("not json\n" + json.dumps(INIT) + "\n")
        assert await run_bridge(url=None, key=None, stdin=stdin, stdout=out) == 0
        first, second = _answers(out)
        assert first == {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": "Parse error: the line is not JSON"},
        }
        assert second["id"] == 1


async def test_the_command_relays_a_real_stdio_session_in_utf8(
    server_env: Callable[..., Settings],
) -> None:
    from notesmcp.services.connect import bridge_command

    async for _stop in _serve(server_env()):
        call = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "nonexistent_tool_ünïcode", "arguments": {}},
        }
        lines = "".join(json.dumps(m, ensure_ascii=False) + "\n" for m in (INIT, INITIALIZED, call))
        # A thread, not an asyncio subprocess: the tests' Windows loop (a selector, for psycopg)
        # cannot start one, and the server keeps answering on the loop meanwhile.
        child = await asyncio.to_thread(
            subprocess.run,
            bridge_command(),
            input=lines.encode("utf-8"),
            capture_output=True,
            timeout=60,
            check=False,
        )
        out, err = child.stdout, child.stderr
        assert child.returncode == 0, err.decode("utf-8", "replace")
        answers = [json.loads(line) for line in out.decode("utf-8").splitlines()]
        assert [a["id"] for a in answers] == [1, 3], "stdout carries only MCP messages"
        assert "ünïcode" in json.dumps(answers[1], ensure_ascii=False)


@pytest.mark.parametrize(
    ("url", "key", "insecure", "refused"),
    [
        ("http://notes.lan:8765", "nmcp_k", False, True),
        ("http://192.168.1.5:8765", "nmcp_k", False, True),
        ("http://notes.lan:8765", "nmcp_k", True, False),
        ("https://notes.example.com", "nmcp_k", False, False),
        ("http://127.0.0.1:8765", "nmcp_k", False, False),
        ("http://localhost:8765", "nmcp_k", False, False),
        ("http://[::1]:8765", "nmcp_k", False, False),
        ("http://notes.lan:8765", None, False, False),
        ("ftp://notes.lan", None, False, True),
    ],
)
def test_a_key_crosses_the_network_only_encrypted(
    url: str, key: str | None, insecure: bool, refused: bool
) -> None:
    assert (plain_text_key_refusal(url, key, insecure=insecure) is not None) is refused


async def test_a_refused_address_sends_nothing_and_exits_2(
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = io.StringIO()
    code = await run_bridge(url="http://notes.lan:9", key="nmcp_k", stdin=_stdin(INIT), stdout=out)
    assert code == 2 and out.getvalue() == ""
    assert "--insecure" in capsys.readouterr().err
