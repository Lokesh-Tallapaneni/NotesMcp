"""``--mcp-bridge``: stdio MCP clients reach the running NotesMCP through its HTTP ``/mcp``.

Each line on stdin is one JSON-RPC message; it is POSTed (MCP Streamable HTTP, keeping the
``Mcp-Session-Id``) and each answer is written to stdout as one line. Messages go in the order
they arrive. When no local app answers, the bridge starts it (the desktop app in the background,
or the systemd service) and waits; it never opens the database itself, so there is never a
second writer.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any, Final
from urllib.parse import urlsplit

import httpx

from notesmcp.config import Settings
from notesmcp.desktop.instance import running_port
from notesmcp.security.trust import is_loopback_host

logger = logging.getLogger(__name__)

START_TIMEOUT_SECS: Final[float] = 20.0
_POLL_SECS: Final[float] = 0.25
# JSON-RPC "server error" range: the bridge could not get an answer from NotesMCP.
_UNREACHABLE: Final[int] = -32000
_REFUSED: Final[int] = -32001
_HEADERS: Final[dict[str, str]] = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}
_SYSTEM_UNIT: Final[Path] = Path("/etc/systemd/system/notesmcp.service")


def _endpoint(url: str) -> str:
    base = url.rstrip("/")
    return base if base.endswith("/mcp") else f"{base}/mcp"


def plain_text_key_refusal(url: str, key: str | None, *, insecure: bool) -> str | None:
    """Why the bridge will not send ``key`` to ``url``, or None: over plain http only loopback."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return f"{url} is not an http:// or https:// address."
    if (
        key
        and parts.scheme == "http"
        and not insecure
        and not is_loopback_host(parts.hostname)
    ):
        return (
            f"{url} is plain http, so the API key would cross the network readable. Use its "
            "https:// address, or pass --insecure if this network is yours alone."
        )
    return None


def _local_endpoint() -> str:
    settings = Settings()
    port = running_port(settings.sqlite_path.parent) or settings.web_port
    return f"http://127.0.0.1:{port}/mcp"


def default_launcher() -> Callable[[], None]:
    """How to start NotesMCP here: its systemd unit if one is installed, else the app."""
    user_unit = Path.home() / ".config/systemd/user/notesmcp.service"
    for unit, scope in ((_SYSTEM_UNIT, []), (user_unit, ["--user"])):
        if unit.exists():
            command = ["systemctl", *scope, "start", "notesmcp"]
            return lambda: _start(command, wait=True)
    if getattr(sys, "frozen", False):
        # notesmcp-cli.exe (a console program) runs the bridge; the window app sits beside it.
        app = Path(sys.executable).with_name("NotesMCP.exe")
        program = app if sys.platform == "win32" and app.exists() else Path(sys.executable)
        command = [str(program), "--background"]
    else:
        command = [sys.executable, "-m", "notesmcp.desktop.app_main", "--background"]
    return lambda: _start(command, wait=False)


def _start(command: list[str], *, wait: bool) -> None:
    # The bridge's stdout is the MCP channel: the child must never write to it.
    quiet: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    try:
        if wait:
            subprocess.run(command, check=False, timeout=30, **quiet)
        elif sys.platform == "win32":
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            subprocess.Popen(command, creationflags=flags, close_fds=True, **quiet)
        else:
            subprocess.Popen(command, start_new_session=True, close_fds=True, **quiet)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("bridge could not start NotesMCP: %s", exc)


async def _answers(http: httpx.AsyncClient, endpoint: str) -> bool:
    try:
        response = await http.get(endpoint.removesuffix("/mcp") + "/healthz", timeout=2)
    except httpx.HTTPError:
        return False
    return response.status_code == 200


async def _reach_local(
    http: httpx.AsyncClient, launch: Callable[[], None], start_timeout: float
) -> str | None:
    endpoint = _local_endpoint()
    if await _answers(http, endpoint):
        return endpoint
    launch()
    deadline = time.monotonic() + start_timeout
    while time.monotonic() < deadline:
        await asyncio.sleep(_POLL_SECS)
        endpoint = _local_endpoint()  # the app may have picked another port
        if await _answers(http, endpoint):
            return endpoint
    return None


def _error(message_id: Any, code: int, text: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": text}}


def _reason(response: httpx.Response) -> str:
    try:
        body = json.loads(response.content)
    except ValueError:
        body = None
    detail = body.get("message") if isinstance(body, dict) else None
    return f"NotesMCP answered {response.status_code}" + (f": {detail}" if detail else "")


class _Bridge:
    def __init__(self, http: httpx.AsyncClient, endpoint: str, key: str | None, out: IO[str]):
        self._http = http
        self._endpoint = endpoint
        self._headers = dict(_HEADERS)
        if key:
            self._headers["Authorization"] = f"Bearer {key}"
        self._out = out

    def write(self, message: Any) -> None:
        self._out.write(json.dumps(message, separators=(",", ":")) + "\n")
        self._out.flush()

    async def forward(self, line: str) -> bool:
        """Send one message and write its answers; False when NotesMCP refused the caller."""
        try:
            message = json.loads(line)
        except ValueError:
            self.write(_error(None, -32700, "Parse error: the line is not JSON"))
            return True
        message_id = message.get("id") if isinstance(message, dict) else None
        try:
            async with self._http.stream(
                "POST", self._endpoint, content=line.encode(), headers=self._headers
            ) as response:
                session = response.headers.get("mcp-session-id")
                if session:
                    self._headers["Mcp-Session-Id"] = session
                if response.status_code in (401, 403):
                    await response.aread()
                    self.write(_error(message_id, _REFUSED, _reason(response)))
                    return False
                if response.status_code >= 400:
                    await response.aread()
                    if message_id is not None:
                        self.write(_error(message_id, _UNREACHABLE, _reason(response)))
                    return True
                if "text/event-stream" in response.headers.get("content-type", ""):
                    async for event_line in response.aiter_lines():
                        if event_line.startswith("data:"):
                            data = event_line[5:].strip()
                            if data:
                                self._out.write(data + "\n")
                                self._out.flush()
                    return True
                body = (await response.aread()).strip()
                if body:  # a notification is answered 202 with no body
                    self._out.write(body.decode() + "\n")
                    self._out.flush()
        except httpx.HTTPError as exc:
            if message_id is not None:
                self.write(_error(message_id, _UNREACHABLE, f"NotesMCP did not answer: {exc}"))
        return True


async def run_bridge(
    *,
    url: str | None,
    key: str | None,
    stdin: IO[str],
    stdout: IO[str],
    launch: Callable[[], None] | None = None,
    start_timeout: float = START_TIMEOUT_SECS,
    insecure: bool = False,
) -> int:
    """Relay stdin to NotesMCP's ``/mcp`` until stdin ends; 1 when NotesMCP is out of reach,
    2 when the address is refused."""
    if url and (refusal := plain_text_key_refusal(url, key, insecure=insecure)):
        print(refusal, file=sys.stderr)
        return 2
    timeout = httpx.Timeout(30.0, read=None)  # a tool call may take long; its answer may stream
    async with httpx.AsyncClient(timeout=timeout) as http:
        if url:
            endpoint = _endpoint(url)
        else:
            found = await _reach_local(http, launch or default_launcher(), start_timeout)
            if found is None:
                print(
                    f"NotesMCP is not running and did not start within {start_timeout:g} seconds. "
                    "Open the app (or on a server: systemctl start notesmcp), then try again.",
                    file=sys.stderr,
                )
                return 1
            endpoint = found
        bridge = _Bridge(http, endpoint, key, stdout)
        while True:
            line = await asyncio.to_thread(stdin.readline)
            if not line:
                return 0
            if line.strip() and not await bridge.forward(line.strip()):
                return 1


__all__ = ["default_launcher", "plain_text_key_refusal", "run_bridge"]
