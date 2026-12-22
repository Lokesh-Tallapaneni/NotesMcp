"""A real `notesmcp` stdio session: the process MCP clients spawn, spoken to over its pipes.

Everything else tests tools through routes or in-process; only this sees the byte stream a client
reads. Stdout must carry JSON-RPC and nothing else: one stray print or stdout log line breaks every
stdio client, so each test reads every line and fails on the first that is not a protocol message.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.mcp_server._helpers import make_server, make_service

READ_TIMEOUT_SECS = 60.0  # the first answer waits for startup and migrations on a cold runner
EXIT_TIMEOUT_SECS = 15.0


def _env(tmp_path: Path, **extra: str) -> dict[str, str]:
    env = {
        **os.environ,
        "NOTESMCP_SQLITE_PATH": str(tmp_path / "notes.db"),
        "NOTESMCP_CONFIG_DIR": str(tmp_path),
        "NOTESMCP_MASTER_KEY": "stdio-test-key",
        "NOTESMCP_SOURCES": "local",
        "NOTESMCP_STDIO_BACKGROUND_SYNC": "0",
        **extra,
    }
    if "NOTESMCP_API_KEY" not in extra:
        env.pop("NOTESMCP_API_KEY", None)
    return env


class StdioSession:
    """A line-at-a-time JSON-RPC client over a child's stdin and stdout."""

    def __init__(self, env: dict[str, str]) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "notesmcp.entrypoint"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        self._lines: queue.Queue[bytes] = queue.Queue()
        self.stderr = bytearray()
        threading.Thread(target=self._pump_stdout, daemon=True).start()
        threading.Thread(target=self._pump_stderr, daemon=True).start()
        self._next_id = 0

    def _pump_stdout(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self._lines.put(line)

    def _pump_stderr(self) -> None:
        assert self.proc.stderr is not None
        for chunk in self.proc.stderr:
            self.stderr += chunk

    def _send(self, message: dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write((json.dumps(message) + "\n").encode())
        self.proc.stdin.flush()

    def _read(self) -> dict[str, Any]:
        try:
            line = self._lines.get(timeout=READ_TIMEOUT_SECS)
        except queue.Empty:
            pytest.fail(f"no answer on stdout; stderr tail:\n{self.stderr.decode()[-2000:]}")
        try:
            message: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError:
            pytest.fail(f"stdout carried a line that is not JSON-RPC: {line[:200]!r}")
        assert message.get("jsonrpc") == "2.0", message
        return message

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._next_id += 1
        self._send(
            {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params or {}}
        )
        while True:
            message = self._read()
            if message.get("id") == self._next_id:
                return message
            # A server notification (log, list changed) is fine; anything else answering is not.
            assert "id" not in message, f"answer for another request: {message}"

    def notify(self, method: str) -> None:
        self._send({"jsonrpc": "2.0", "method": method})

    def initialize(self) -> dict[str, Any]:
        answer = self.request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "stdio-test", "version": "0"},
            },
        )
        self.notify("notifications/initialized")
        return answer

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[bool, Any]:
        """``(is_error, payload)``: the payload is the tool's JSON, or its text when not JSON."""
        result = self.request("tools/call", {"name": name, "arguments": arguments})["result"]
        text = result["content"][0]["text"]
        try:
            payload: Any = json.loads(text)
        except json.JSONDecodeError:
            payload = text
        return bool(result.get("isError")), payload

    def close(self) -> int:
        """Close stdin, as a client does when it quits, and return the exit code."""
        assert self.proc.stdin is not None
        self.proc.stdin.close()
        try:
            return self.proc.wait(timeout=EXIT_TIMEOUT_SECS)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            pytest.fail("the stdio server did not exit after its client closed stdin")

    def leftover_stdout(self) -> list[bytes]:
        out = []
        while not self._lines.empty():
            out.append(self._lines.get())
        return out


@pytest.fixture
def session(tmp_path: Path) -> Iterator[StdioSession]:
    s = StdioSession(_env(tmp_path))
    yield s
    if s.proc.poll() is None:
        s.proc.kill()
        s.proc.wait()


async def _in_process_tool_names() -> set[str]:
    svc = await make_service()
    try:
        server = await make_server(svc)
        resp = await server.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        )
    finally:
        # The cache belongs to whoever opened it; its open connection thread would keep the
        # test process alive.
        await svc.close()
        await svc.cache.close()
    return {tool["name"] for tool in resp["result"]["tools"]}


async def test_the_handshake_and_listing_match_the_in_process_server(session: StdioSession) -> None:
    init = session.initialize()["result"]
    assert init["serverInfo"]["name"] == "NotesMCP"
    assert "notes and tasks" in init["instructions"]
    assert "tools" in init["capabilities"]
    listed = {tool["name"] for tool in session.request("tools/list")["result"]["tools"]}
    assert listed == await _in_process_tool_names()


def test_a_written_item_is_found_and_the_stream_stays_clean(session: StdioSession) -> None:
    session.initialize()
    is_error, created = session.call("create_item", {"title": "Pay rent", "is_task": True})
    assert not is_error, created
    assert created["title"] == "Pay rent" and created["source"] == "local"
    is_error, found = session.call("search_items", {"q": "rent"})
    assert not is_error, found
    assert [item["id"] for item in found["items"]] == [created["id"]]
    assert session.close() == 0
    assert session.leftover_stdout() == []
    assert b"stdio_identity" in session.stderr  # the logs went to stderr, where they belong


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"title": 5}, "expected a string"),
        ({"title": "x", "bogus": 1}, "unknown argument bogus"),
    ],
)
def test_a_bad_argument_is_a_tool_error_and_the_session_carries_on(
    session: StdioSession, arguments: dict[str, Any], expected: str
) -> None:
    session.initialize()
    is_error, payload = session.call("create_item", arguments)
    assert is_error
    assert expected in json.dumps(payload)
    is_error, _ = session.call("find_items", {})
    assert not is_error


def test_an_unknown_tool_is_a_protocol_error(session: StdioSession) -> None:
    session.initialize()
    answer = session.request("tools/call", {"name": "no_such_tool", "arguments": {}})
    assert answer["error"]["code"] == -32602
    assert "no_such_tool" in answer["error"]["message"]


def test_a_read_key_can_read_but_not_write(tmp_path: Path) -> None:
    minted = subprocess.run(
        [sys.executable, "-m", "notesmcp.entrypoint", "--mint-key", "reader", "--scope", "read"],
        env=_env(tmp_path),
        capture_output=True,
        text=True,
        timeout=READ_TIMEOUT_SECS,
        check=True,
    )
    token = minted.stdout.strip().splitlines()[-1]
    assert token.startswith("nmcp_")
    s = StdioSession(_env(tmp_path, NOTESMCP_API_KEY=token))
    try:
        s.initialize()
        is_error, payload = s.call("create_item", {"title": "Not allowed"})
        assert is_error
        assert payload["code"] == "insufficient_scope"
        assert payload["details"] == {"needed": "write", "actual": "read"}
        is_error, found = s.call("find_items", {})
        assert not is_error and found["items"] == []
        assert s.close() == 0
    finally:
        if s.proc.poll() is None:
            s.proc.kill()
            s.proc.wait()
