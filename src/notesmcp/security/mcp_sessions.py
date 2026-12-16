"""The MCP sessions this server issued, so other channels can tell a live id from a made-up one.

A keyless MCP caller's identity is derived from its ``Mcp-Session-Id``. Veloce refuses an id it
never issued on ``/mcp`` itself, but keeps its list private; handing it this store as its session
backend lets the agents push channel ask the same question before it opens that caller's inbox.
"""

from __future__ import annotations

import time

from veloce.contrib.mcp.transports.session_store import SessionRecord

# Matches Veloce's own cap: minting a session costs one request, so the store stays bounded.
_MAX_SESSIONS = 10_000


class LiveMcpSessions:
    """A Veloce ``SessionBackend`` kept in this process (NotesMCP runs one worker)."""

    def __init__(self, *, max_sessions: int = _MAX_SESSIONS) -> None:
        self._records: dict[str, tuple[SessionRecord, float]] = {}
        self._max = max_sessions

    async def read(self, session_id: str) -> SessionRecord | None:
        entry = self._records.get(session_id)
        if entry is None:
            return None
        record, expires_at = entry
        if expires_at <= time.monotonic():
            del self._records[session_id]
            return None
        return record

    async def write(self, session_id: str, record: SessionRecord, ttl: float) -> None:
        self._records.pop(session_id, None)
        self._expire()
        while len(self._records) >= self._max:
            del self._records[next(iter(self._records))]
        self._records[session_id] = (record, time.monotonic() + ttl)

    async def delete(self, session_id: str) -> None:
        self._records.pop(session_id, None)

    async def is_live(self, session_id: str) -> bool:
        return await self.read(session_id) is not None

    def _expire(self) -> None:
        # Oldest write first, so the walk stops at the first record still in date.
        now = time.monotonic()
        for session_id, (_, expires_at) in list(self._records.items()):
            if expires_at > now:
                break
            del self._records[session_id]
