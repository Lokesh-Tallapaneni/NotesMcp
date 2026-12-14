"""Unit tests for ``ProjectIdCache``.

The integrated upsert-once-per-sync path is already covered by
``tests/sources/test_azure_source.py``, ``test_github_source.py``, and
``test_notion_source.py``. This file pins the cache's own contract — in-memory
idempotency, and that ``reset()`` re-resolves via ``get_project_by_external``
so it never mints a duplicate row.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.sources._project_cache import ProjectIdCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Any) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_ensure_is_idempotent_in_memory(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Second call with the same external id hits the in-memory cache."""
    projects = ProjectIdCache(cache.get_source_store("src"))

    first = await projects.ensure(external_id="org/repo", display_name="Repo")
    second = await projects.ensure(external_id="org/repo", display_name="Repo")
    assert first == second

    # After the cache is warm, ensure must not re-query or re-upsert.
    calls: dict[str, int] = {"get": 0, "upsert": 0}
    original_get = cache.get_project_by_external
    original_upsert = cache.upsert_project

    async def counting_get(**kwargs: Any) -> Any:
        calls["get"] += 1
        return await original_get(**kwargs)

    async def counting_upsert(**kwargs: Any) -> None:
        calls["upsert"] += 1
        await original_upsert(**kwargs)

    monkeypatch.setattr(cache, "get_project_by_external", counting_get)
    monkeypatch.setattr(cache, "upsert_project", counting_upsert)

    third = await projects.ensure(external_id="org/repo", display_name="Repo")
    assert third == first
    assert calls == {"get": 0, "upsert": 0}


async def test_reset_reresolves_via_get_project_by_external(cache: UnifiedCache) -> None:
    """After reset(), ensure() re-resolves the existing row instead of minting a new id."""
    projects = ProjectIdCache(cache.get_source_store("src"))
    first = await projects.ensure(external_id="org/repo", display_name="Repo")

    projects.reset()

    second = await projects.ensure(external_id="org/repo", display_name="Repo")
    assert first == second

    rows = await cache.list_project_rows(source="src")
    assert len(rows) == 1
    assert rows[0]["id"] == first


@pytest.mark.parametrize(
    ("name", "archived"), [("Renamed", False), ("Repo", True), ("Renamed", True)]
)
async def test_changed_name_or_archived_is_written_again(
    cache: UnifiedCache, name: str, archived: bool
) -> None:
    """A container renamed or archived upstream updates its row, keeping the id."""
    projects = ProjectIdCache(cache.get_source_store("src"))
    first = await projects.ensure(external_id="org/repo", display_name="Repo")

    second = await projects.ensure(external_id="org/repo", display_name=name, archived=archived)

    assert second == first
    rows = await cache.list_project_rows(source="src")
    assert [(r["id"], r["name"], bool(r["archived"])) for r in rows] == [(first, name, archived)]


async def test_ensure_distinguishes_external_ids(cache: UnifiedCache) -> None:
    """Different external ids mint distinct project rows."""
    projects = ProjectIdCache(cache.get_source_store("src"))
    a = await projects.ensure(external_id="org/a", display_name="A")
    b = await projects.ensure(external_id="org/b", display_name="B")
    assert a != b
    rows = {r["external_id"]: r["id"] for r in await cache.list_project_rows(source="src")}
    assert rows == {"org/a": a, "org/b": b}
