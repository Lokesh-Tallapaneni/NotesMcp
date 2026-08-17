"""agent_context() must kick on-access syncs for stale sources."""

from __future__ import annotations

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from tests.aggregator.test_agent_context import _NoopSource


@pytest.mark.asyncio
async def test_agent_context_kicks_stale_sources(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    svc = AggregatorService(
        cache=cache,
        sources={
            "local": _NoopSource("local", is_remote=False),
            "github": _NoopSource("github"),
        },
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    try:
        calls: list[None] = []

        async def fake_kick() -> list[str]:
            calls.append(None)
            return []

        # agent_context() lives on the views collaborator and calls
        # self._sync.kick_stale_syncs — patching svc.kick_stale_syncs
        # (a thin proxy) does not intercept the internal call after F9.
        monkeypatch.setattr(svc._sync, "kick_stale_syncs", fake_kick)
        await svc.agent_context()
        assert len(calls) == 1
    finally:
        await cache.close()
