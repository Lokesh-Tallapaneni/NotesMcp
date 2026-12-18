"""``notesmcp agent channel``: a stdio MCP server that pushes the inbox into a running Claude Code.

It declares Claude Code's ``claude/channel`` capability, so each incoming message arrives in the
session as a ``<channel>`` event (``notifications/claude/channel``), and offers a ``reply`` tool
that answers the message and marks it read. While channels are a research preview, a server
that is not a plugin loads with ``claude --dangerously-load-development-channels server:<name>``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sys
import threading
from collections.abc import Callable
from typing import Any, Final

import httpx

from notesmcp.agent_sessions.fence import clean_name, fence, fence_note, new_marker
from notesmcp.agent_sessions.listen import (
    KEY_REFUSED_EXIT,
    InboxWatcher,
    Incoming,
    KeyRefusedError,
    refusal_reason,
    refused_text,
)

logger = logging.getLogger(__name__)

SERVER_NAME: Final = "notesmcp-inbox"
DEFAULT_PROTOCOL: Final = "2025-06-18"
INSTRUCTIONS: Final = (
    "Messages from other agents (and the people using NotesMCP) arrive as "
    '<channel source="notesmcp-inbox" from="..." from_name="..." message_id="...">. '
    "Answer one with the reply tool, passing its message_id; that also marks it read."
)
REPLY_TOOL: Final = {
    "name": "reply",
    "description": "Answer a message that arrived on this channel, and mark it read.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "message_id": {"type": "string", "description": "The message_id of the message."},
            "text": {"type": "string", "description": "Your answer."},
        },
        "required": ["message_id", "text"],
    },
}


# Three outcomes, so a model never resends what may have arrived: sent, not sent, or unknown.
_SENT: Final = {
    "delivered": "Sent to {to}.",
    "queued": "Sent to {to}; it is busy and reads it after its current turn.",
    "waiting_for_approval": "Sent to {to}; it waits for the owner's approval first.",
    "waiting_for_usage_limit": "Sent to {to}; it reads it once its usage limit resets.",
}
_NOT_REACHED: Final = (
    "Not sent: cannot reach the server. Call reply again with the same message_id and text."
)
_UNKNOWN: Final = (
    "It is not known whether this reached {to}: the server did not answer. Call reply again "
    "with the same message_id and text to find out; it is never sent twice."
)


def frame(message: Incoming) -> str:
    """The message as the session reads it: fenced with its own marker, as managed turns are, so
    a body cannot imitate the channel's wrapper or the person."""
    marker = new_marker()
    sender = message.from_prefix
    name = clean_name(message.from_name)
    writer = sender if name == sender else f"{name} ({sender})"
    body = fence(message.body, marker=marker, writer=writer)
    return f"{fence_note(marker)}Message from {writer}:\n{body}"


class ChannelServer:
    """Answers MCP requests from ``read_line`` and pushes inbox messages through ``write``."""

    def __init__(
        self,
        watcher: InboxWatcher,
        *,
        read_line: Callable[[], str],
        write: Callable[[str], None],
    ) -> None:
        self._watcher = watcher
        self._read_line = read_line
        self._write = write
        self._ready = asyncio.Event()
        self._senders: dict[str, str] = {}
        # Answered messages whose read mark has not reached the server yet.
        self._unacked: set[str] = set()

    def _send(self, message: dict[str, Any]) -> None:
        self._write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False))

    async def run(self) -> int:
        """Serve until stdin closes; ``KEY_REFUSED_EXIT`` when the key is refused."""
        await self._watcher.once_reachable(self._watcher.whoami)
        lines: asyncio.Queue[str] = asyncio.Queue()
        self._start_reader(lines)
        pusher = asyncio.create_task(self._push())
        try:
            while True:
                next_line = asyncio.create_task(lines.get())
                pending: list[asyncio.Future[Any]] = [next_line, pusher]
                done, _ = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                if pusher in done:
                    next_line.cancel()
                    pusher.result()
                    return 0
                line = next_line.result()
                if not line:
                    return 0
                await self._handle(line)
        finally:
            pusher.cancel()
            with contextlib.suppress(asyncio.CancelledError, KeyRefusedError):
                await pusher

    def _start_reader(self, lines: asyncio.Queue[str]) -> None:
        """Read stdin on a daemon thread, so a blocked read never holds the process open."""
        loop = asyncio.get_running_loop()

        def read() -> None:
            while True:
                line = self._read_line()
                try:
                    loop.call_soon_threadsafe(lines.put_nowait, line)
                except RuntimeError:
                    return  # the server already finished and closed its loop
                if not line:
                    return

        threading.Thread(target=read, name="channel-stdin", daemon=True).start()

    async def _push(self) -> None:
        await self._ready.wait()
        async for message in self._watcher.messages():
            self._senders[message.id] = message.from_prefix
            self._send(
                {
                    "method": "notifications/claude/channel",
                    "params": {
                        "content": frame(message),
                        "meta": {
                            "from": message.from_prefix,
                            "from_name": clean_name(message.from_name),
                            "message_id": message.id,
                        },
                    },
                }
            )

    async def _handle(self, line: str) -> None:
        try:
            request = json.loads(line)
        except ValueError:
            self._send({"id": None, "error": {"code": -32700, "message": "not JSON"}})
            return
        if not isinstance(request, dict):
            return
        method, request_id = request.get("method"), request.get("id")
        raw = request.get("params")
        params: dict[str, Any] = raw if isinstance(raw, dict) else {}
        if request_id is None:
            if method == "notifications/initialized":
                self._ready.set()
            return
        try:
            result = await self._answer(str(method), params or {})
        except LookupError:
            error = {"code": -32601, "message": f"method not found: {method}"}
            self._send({"id": request_id, "error": error})
            return
        self._send({"id": request_id, "result": result})

    async def _answer(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            return {
                "protocolVersion": params.get("protocolVersion") or DEFAULT_PROTOCOL,
                "capabilities": {"experimental": {"claude/channel": {}}, "tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": "1"},
                "instructions": INSTRUCTIONS,
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [REPLY_TOOL]}
        if method == "tools/call":
            return await self._call_tool(params)
        raise LookupError(method)

    async def _call_tool(self, params: dict[str, Any]) -> dict[str, Any]:
        given = params.get("arguments")
        args: dict[str, Any] = given if isinstance(given, dict) else {}
        if params.get("name") != "reply":
            return _tool_error(f"unknown tool: {params.get('name')}")
        await self._ack_answered()
        message_id = str(args.get("message_id") or "")
        text = str(args.get("text") or "")
        to = self._senders.get(message_id)
        if to is None:
            return _tool_error(f"no message {message_id!r} arrived on this channel")
        if not text.strip():
            return _tool_error("text is empty")
        # One key per answered message: calling again after a lost answer never sends twice.
        send = {"to_prefix": to, "body": text, "reply_to": message_id}
        try:
            sent = await self._watcher.call(
                "POST", "/agents/send", {**send, "idempotency_key": f"channel:{message_id}"}
            )
        except KeyRefusedError as e:
            return _tool_error(refused_text(e))
        except (httpx.ConnectError, httpx.ConnectTimeout):
            return _tool_error(_NOT_REACHED)
        except httpx.HTTPStatusError as e:
            return _tool_error(f"Not sent: {refusal_reason(e.response)}")
        except httpx.TransportError:
            return _tool_error(_UNKNOWN.format(to=to))
        self._unacked.add(message_id)
        await self._ack_answered()
        status = sent.get("status") if isinstance(sent, dict) else None
        said = _SENT.get(str(status), _SENT["delivered"]).format(to=to)
        return {"content": [{"type": "text", "text": said}]}

    async def _ack_answered(self) -> None:
        """Mark answered messages read; one the server did not hear is tried again next time."""
        if not self._unacked:
            return
        ids = sorted(self._unacked)
        try:
            await self._watcher.call("POST", "/agents/ack", {"message_ids": ids})
        except (httpx.HTTPError, KeyRefusedError) as e:
            logger.warning("channel_ack_failed", extra={"messages": len(ids), "error": str(e)})
            return
        self._unacked.difference_update(ids)


def _tool_error(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": True}


async def serve_channel(
    server: str,
    key: str | None,
    *,
    read_line: Callable[[], str] = sys.stdin.readline,
    write: Callable[[str], None] | None = None,
    say: Callable[[str], None],
) -> int:
    def to_stdout(text: str) -> None:
        sys.stdout.write(text + "\n")
        sys.stdout.flush()

    async with InboxWatcher(server, key, say=say) as watcher:
        channel = ChannelServer(watcher, read_line=read_line, write=write or to_stdout)
        try:
            return await channel.run()
        except KeyRefusedError as e:
            say(refused_text(e))
            return KEY_REFUSED_EXIT


__all__ = ["INSTRUCTIONS", "REPLY_TOOL", "ChannelServer", "frame", "serve_channel"]
