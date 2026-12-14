"""The issued-MCP-session store: what it answers, when a session lapses, and its bound."""

from __future__ import annotations

import pytest
from veloce.contrib.mcp.transports.session_store import SessionRecord

from notesmcp.security import mcp_sessions
from notesmcp.security.mcp_sessions import LiveMcpSessions

RECORD = SessionRecord(initialized=True)


async def test_only_an_issued_session_is_live() -> None:
    store = LiveMcpSessions()
    await store.write("issued", RECORD, 60)
    assert await store.is_live("issued")
    assert not await store.is_live("made-up")


async def test_a_session_lapses_after_its_idle_time(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [100.0]
    monkeypatch.setattr(mcp_sessions.time, "monotonic", lambda: now[0])
    store = LiveMcpSessions()
    await store.write("issued", RECORD, 60)
    now[0] = 161.0
    assert not await store.is_live("issued")


async def test_an_ended_session_is_no_longer_live() -> None:
    store = LiveMcpSessions()
    await store.write("issued", RECORD, 60)
    await store.delete("issued")
    assert not await store.is_live("issued")


async def test_a_flood_of_sessions_drops_the_oldest() -> None:
    store = LiveMcpSessions(max_sessions=2)
    for name in ("first", "second", "third"):
        await store.write(name, RECORD, 60)
    assert [await store.is_live(n) for n in ("first", "second", "third")] == [False, True, True]
