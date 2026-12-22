"""``notesmcp agent listen``: one JSON line per message that arrives for a key.

For a session you run yourself: in Claude Code, run it under the Monitor tool and each line wakes
the session, which then reads with ``receive_messages`` and answers with ``send_message``. The
watcher pushes on the server's ``/api/v1/messages/ws`` and reads unread messages over REST, so a
message sent while it was reconnecting still arrives.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from typing import Any, Final, TypeVar

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus

from notesmcp.core.paths import API_PREFIX

logger = logging.getLogger(__name__)

PREVIEW_CHARS: Final = 200
MAX_BACKOFF_S: Final = 30.0
KEY_REFUSED_EXIT: Final = 2
_KEY_CLOSE_CODES: Final = frozenset({4001, 4003})
_HEADERS: Final = {"X-Requested-With": "NotesMCP"}

T = TypeVar("T")


class KeyRefusedError(Exception):
    """The server does not accept this key (wrong, revoked or expired), or wants one."""

    def __init__(self, reason: str, *, keyless: bool = False) -> None:
        super().__init__(reason)
        self.keyless = keyless


@dataclass(frozen=True, slots=True)
class Incoming:
    id: str
    from_prefix: str
    from_name: str
    body: str


class InboxWatcher:
    """Yields each unread message for the key once, reconnecting until cancelled."""

    def __init__(
        self,
        server: str,
        key: str | None,
        *,
        say: Callable[[str], None],
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._server = server.rstrip("/")
        self._auth = {"Authorization": f"Bearer {key}"} if key else {}
        self._say = say
        self._http = httpx.AsyncClient(
            base_url=f"{self._server}{API_PREFIX}",
            headers={**_HEADERS, **self._auth},
            timeout=30,
            transport=transport,
        )
        self._seen: set[str] = set()
        self._names: dict[str, str] = {}

    async def __aenter__(self) -> InboxWatcher:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._http.aclose()

    async def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        """One REST call; a refused key raises ``KeyRefusedError``."""
        response = await self._http.request(method, path, json=body)
        if response.status_code in (401, 403):
            raise KeyRefusedError(refusal_reason(response), keyless=not self._auth)
        response.raise_for_status()
        return response.json() if response.content else None

    async def once_reachable(self, step: Callable[[], Awaitable[T]]) -> T:
        """Run ``step``, waiting with backoff while the server cannot be reached."""
        backoff = 1.0
        while True:
            try:
                return await step()
            except httpx.TransportError:
                self._say(f"cannot reach {self._server}; trying again in {backoff:.0f} s")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF_S)

    async def whoami(self) -> dict[str, Any]:
        answer: dict[str, Any] = await self.call("GET", "/messages/peers/me")
        return answer

    async def messages(self) -> AsyncIterator[Incoming]:
        backoff = 1.0
        url = self._server.replace("http", "ws", 1) + f"{API_PREFIX}/messages/ws"
        while True:
            try:
                async with connect(url, additional_headers=self._auth) as ws:
                    backoff = 1.0
                    for message in await self._unread():
                        yield message
                    async for _frame in ws:
                        for message in await self._unread():
                            yield message
            except ConnectionClosed as e:
                if e.rcvd is not None and e.rcvd.code in _KEY_CLOSE_CODES:
                    reason = e.rcvd.reason or "the key was refused"
                    raise KeyRefusedError(reason, keyless=not self._auth) from e
            except InvalidStatus as e:
                if e.response.status_code in (401, 403):
                    status = f"HTTP {e.response.status_code}"
                    raise KeyRefusedError(status, keyless=not self._auth) from e
            except (
                OSError,
                InvalidHandshake,
                httpx.TransportError,
                httpx.HTTPStatusError,
                TimeoutError,
            ):
                pass
            self._say(f"lost the connection to {self._server}; trying again in {backoff:.0f} s")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF_S)

    async def _unread(self) -> list[Incoming]:
        answer = await self.call("POST", "/messages/receive", {})
        rows = answer.get("messages") or []
        unread = {str(r["id"]) for r in rows}
        fresh = [r for r in rows if str(r["id"]) not in self._seen]
        # Forget what was read since, so the set never outgrows the inbox.
        self._seen = (self._seen & unread) | {str(r["id"]) for r in fresh}
        return [
            Incoming(
                id=str(r["id"]),
                from_prefix=str(r["from_prefix"]),
                from_name=await self._name(str(r["from_prefix"])),
                body=str(r["body"]),
            )
            for r in fresh
        ]

    async def _name(self, prefix: str) -> str:
        if prefix not in self._names:
            answer = await self.call("GET", "/messages/peers?limit=500")
            for agent in answer.get("items") or []:
                self._names[str(agent["prefix"])] = str(agent["display_name"])
            self._names.setdefault(prefix, prefix)
        return self._names[prefix]


def refusal_reason(response: httpx.Response) -> str:
    """The server's sentence for a refused call, else its status."""
    try:
        return str(response.json().get("message") or response.status_code)
    except ValueError:
        return f"HTTP {response.status_code}"


def refused_text(error: KeyRefusedError) -> str:
    if error.keyless:
        return (
            f"The server needs a key ({error}). Pass --key or set NOTESMCP_API_KEY; "
            "while agents run on that server, a program on its computer needs one too."
        )
    return (
        f"The server refused this key ({error}). Check --key or NOTESMCP_API_KEY; "
        "a revoked or expired key needs a new one in Settings, API keys."
    )


def line_for(message: Incoming) -> str:
    """The JSON line printed for one message."""
    return json.dumps(
        {
            "id": message.id,
            "from": message.from_prefix,
            "from_name": message.from_name,
            "preview": message.body[:PREVIEW_CHARS],
        },
        ensure_ascii=False,
    )


async def listen(
    server: str,
    key: str | None,
    *,
    name: str | None = None,
    out: Callable[[str], None],
    say: Callable[[str], None],
) -> int:
    """Print each incoming message as a line until cancelled; 2 when the key is refused."""
    async with InboxWatcher(server, key, say=say) as watcher:
        try:
            if name:
                body = {"display_name": name}
                register = partial(watcher.call, "POST", "/messages/peers/me", body)
                await watcher.once_reachable(register)
            me = await watcher.once_reachable(watcher.whoami)
            if not me.get("registered"):
                say(
                    "this key is not registered as an agent, so others cannot message it yet; "
                    "pass --name to register it"
                )
            say(f"listening for messages to {me.get('prefix')}")
            async for message in watcher.messages():
                out(line_for(message))
        except KeyRefusedError as e:
            say(refused_text(e))
            return KEY_REFUSED_EXIT
    return 0


def print_line(text: str) -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def print_note(text: str) -> None:
    sys.stderr.write(text + "\n")
    sys.stderr.flush()


__all__ = [
    "KEY_REFUSED_EXIT",
    "InboxWatcher",
    "Incoming",
    "KeyRefusedError",
    "line_for",
    "listen",
    "print_line",
    "print_note",
    "refusal_reason",
    "refused_text",
]
