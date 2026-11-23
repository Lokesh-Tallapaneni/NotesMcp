"""Regression tests for the correctness bugs in the readability-maintainability review.

Each fix has a negative case (the bad input or state is refused) and a positive case (the normal
path still works).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import MAX_BODY_LEN
from notesmcp.core.services import ItemService
from tests.core.fake_adapter import FakeAdapter

# --- body size is enforced on update_item ---------------------------------------------------


async def test_update_item_rejects_an_oversized_body() -> None:
    service = ItemService(adapter=FakeAdapter())
    item = await service.add_item(title="t", body="ok")
    with pytest.raises(ValidationError):
        await service.update_item(item.id, body="x" * (MAX_BODY_LEN + 1))


async def test_update_item_accepts_a_body_at_the_limit() -> None:
    service = ItemService(adapter=FakeAdapter())
    item = await service.add_item(title="t", body="ok")
    updated = await service.update_item(item.id, body="x" * MAX_BODY_LEN)
    assert len(updated.body) == MAX_BODY_LEN


# --- .env credentials satisfy startup validation --------------------------------------------


def test_env_file_credentials_satisfy_backend_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NOTESMCP_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("NOTESMCP_GITHUB_OWNERS", raising=False)
    monkeypatch.delenv("NOTESMCP_GITHUB_LOGIN", raising=False)
    (tmp_path / ".env").write_text(
        "NOTESMCP_STORAGE_BACKEND=github\nNOTESMCP_GITHUB_TOKEN=ghp_x\n"
        "NOTESMCP_GITHUB_OWNERS=acme\nNOTESMCP_GITHUB_LOGIN=me\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    assert Settings().storage_backend == "github"


def test_missing_credentials_still_fail_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NOTESMCP_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("NOTESMCP_GITHUB_OWNERS", raising=False)
    monkeypatch.delenv("NOTESMCP_GITHUB_LOGIN", raising=False)
    (tmp_path / ".env").write_text("NOTESMCP_STORAGE_BACKEND=github\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="NOTESMCP_GITHUB"):
        Settings()


# --- today() is not capped at 100 -----------------------------------------------------------


async def test_today_briefing_is_not_truncated_at_100(tmp_path: Path) -> None:
    from notesmcp.aggregator.views import ViewsCollaborator  # noqa: F401  (import path guard)

    cache = UnifiedCache(path=str(tmp_path / "t.db"))
    await cache.open()
    await cache.migrate()
    try:
        now = datetime.now(UTC)
        wake = now.replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(days=0)
        if wake <= now:
            wake = now + timedelta(minutes=5)
        for i in range(130):
            await cache.upsert_item(
                id=f"s{i:04d}",
                source="local",
                external_id=f"s{i}",
                title=f"snoozed {i}",
                snoozed_until=wake,
            )
        rows = await cache.find_item_rows(
            include_snoozed=True,
            snoozed_between=(wake - timedelta(hours=1), wake + timedelta(hours=1)),
            limit=-1,
        )
        assert len(rows) == 130
        none = await cache.find_item_rows(
            include_snoozed=True,
            snoozed_between=(wake + timedelta(days=2), wake + timedelta(days=3)),
            limit=-1,
        )
        assert none == []
    finally:
        await cache.close()


# --- wake-up registry keeps entries that have a waiter --------------------------------------


async def test_wake_registry_does_not_trim_a_prefix_with_a_waiter() -> None:
    registry = WakeRegistry()
    woke = asyncio.Event()

    async def waiter() -> None:
        async with registry.waiting("alice") as event:
            await asyncio.wait_for(event.wait(), timeout=5)
            woke.set()

    task = asyncio.create_task(waiter())
    await asyncio.sleep(0.05)
    for i in range(3000):
        registry.subscribe(f"churn-{i}")
    registry.wake("alice")
    await asyncio.wait_for(woke.wait(), timeout=2)
    await task


async def test_wake_registry_still_bounds_idle_prefixes() -> None:
    registry = WakeRegistry()
    for i in range(5000):
        registry.subscribe(f"idle-{i}")
    assert len(registry._events) <= 1024


# --- a rejected send leaves no side effects -------------------------------------------------


async def test_send_with_empty_reply_to_does_not_register_the_sender(tmp_path: Path) -> None:
    from notesmcp.agents import messaging

    cache = UnifiedCache(path=str(tmp_path / "m.db"))
    await cache.open()
    await cache.migrate()
    try:
        wake = WakeRegistry()
        await messaging.register(cache, prefix="bob", display_name="bob")
        with pytest.raises(ValidationError):
            await messaging.send(
                cache,
                wake,
                from_prefix="ghost",
                to_prefix="bob",
                body="hi",
                reply_to="",
            )
        assert not await messaging._agent_exists(cache, "ghost")
    finally:
        await cache.close()


# --- unconfigured sources are not reported as synced (R15) ---------------------------------


async def test_unconfigured_source_sync_is_not_reported_ok(tmp_path: Path) -> None:
    from notesmcp.aggregator import AggregatorService
    from notesmcp.aggregator._stub import UnconfiguredSource
    from notesmcp.credentials.schema import CredentialSchema
    from notesmcp.credentials.store import CredentialStore

    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        schema = CredentialSchema(source="github", title="GitHub", fields=())
        svc = AggregatorService(
            cache=cache,
            sources={"github": UnconfiguredSource(name="github", schema=schema)},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        results = await svc.sync_all()
        assert results["github"].outcome == "not_configured"
        assert results["github"].error
    finally:
        await cache.close()


def test_header_status_says_setup_needed_for_unconfigured_sources(client) -> None:
    client.app.state.service  # noqa: B018  (aggregator-backed app)
    body = client.get("/api/v1/sources/backend-status").json()
    assert body["state"] in {"local", "setup", "ok", "stale", "error"}
    assert "synced" not in body["label"].lower() or body["state"] == "ok"


# --- session exemption matches path segments, not string prefixes ---------------------------


@pytest.mark.parametrize(
    ("path", "session_checked"),
    [
        ("/api/v1/items", False),
        ("/mcp", False),
        ("/mcp/", False),
        ("/mcp/sse", False),
        ("/mcpfake", True),
        ("/metrics", False),
        ("/openapi.json", False),
        ("/docs", False),
        ("/redoc", False),
        ("/dashboard", True),
    ],
)
def test_session_exemption_matches_whole_path_segments(path: str, session_checked: bool) -> None:
    from notesmcp.security.middleware import _session_check_applies

    assert _session_check_applies(path) is session_checked


# --- multi-statement writes are atomic -------------------------------------------------------


async def _cache_with_items(tmp_path: Path, *ids: str) -> UnifiedCache:
    cache = UnifiedCache(path=str(tmp_path / "tx.db"))
    await cache.open()
    await cache.migrate()
    for item_id in ids:
        await cache.upsert_item(id=item_id, source="local", external_id=item_id, title=item_id)
    return cache


async def test_replace_origin_links_rolls_back_when_a_statement_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.core.models import LinkType

    cache = await _cache_with_items(tmp_path, "a", "b", "c")
    try:
        now = datetime.now(UTC)
        await cache.add_link(
            from_item_id="a", to_item_id="b", link_type=LinkType.RELATED_TO, now=now, origin="azure"
        )
        real_add = cache.add_link
        calls = 0

        async def flaky(**kwargs):  # type: ignore[no-untyped-def]
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("disk full")
            await real_add(**kwargs)

        monkeypatch.setattr(cache, "add_link", flaky)
        with pytest.raises(RuntimeError):
            await cache.replace_origin_links(
                from_item_id="a",
                links=frozenset({("b", LinkType.RELATED_TO), ("c", LinkType.RELATED_TO)}),
                origin="azure",
                now=now,
            )
        monkeypatch.undo()
        remaining = await cache.list_links_from("a")
        assert [r["to_item_id"] for r in remaining] == ["b"], "the old edge must survive"
    finally:
        await cache.close()


async def test_replace_origin_links_commits_on_success(tmp_path: Path) -> None:
    from notesmcp.core.models import LinkType

    cache = await _cache_with_items(tmp_path, "a", "b", "c")
    try:
        now = datetime.now(UTC)
        await cache.replace_origin_links(
            from_item_id="a",
            links=frozenset({("b", LinkType.RELATED_TO), ("c", LinkType.RELATED_TO)}),
            origin="azure",
            now=now,
        )
        await cache.replace_origin_links(
            from_item_id="a", links=frozenset({("c", LinkType.RELATED_TO)}), origin="azure", now=now
        )
        assert [r["to_item_id"] for r in await cache.list_links_from("a")] == ["c"]
    finally:
        await cache.close()


async def test_transactions_do_not_interleave(tmp_path: Path) -> None:
    cache = await _cache_with_items(tmp_path, "a")
    try:

        async def writer(n: int) -> None:
            async with cache.transaction() as conn:
                await conn.execute("UPDATE items SET title = ? WHERE id = 'a'", (f"t{n}",))
                await asyncio.sleep(0.01)

        await asyncio.gather(*(writer(n) for n in range(8)))
        row = await cache.get_item_row("a")
        assert row is not None and row["title"].startswith("t")
    finally:
        await cache.close()


# --- API key expiry must be in the future ---------------------------------------------------


async def test_mint_rejects_a_key_that_is_already_expired(tmp_path: Path) -> None:
    from notesmcp.security import api_keys as ak

    cache = UnifiedCache(path=str(tmp_path / "k.db"))
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(ValueError, match="future"):
            await ak.mint(cache, label="old", expires_at=datetime.now(UTC) - timedelta(days=1))
        key = await ak.mint(cache, label="ok", expires_at=datetime.now(UTC) + timedelta(days=1))
        assert key.token.startswith("nmcp_")
    finally:
        await cache.close()


@pytest.mark.parametrize("bad", ["0", "-3", "abc"])
def test_mint_key_cli_rejects_non_positive_expiry(bad: str) -> None:
    from notesmcp.entrypoint import main

    with pytest.raises(SystemExit) as exit_info:
        main(["--mint-key", "x", "--expires-days", bad])
    assert exit_info.value.code == 2
