"""People per project and the mentions index, on a real cache."""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache._project_people import StoredPerson
from notesmcp.cache.unified import _MIGRATIONS_DIR, UnifiedCache
from notesmcp.core.errors import ConflictError, NotFoundError
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    try:
        yield c
    finally:
        await c.close()


def _person(pid: str, name: str) -> StoredPerson:
    return StoredPerson(
        person_id=pid, display_name=name, detail=None, native_id=None, origin="source"
    )


async def test_replace_source_people_keeps_local_rows(cache: UnifiedCache) -> None:
    await cache.add_local_person("p1", "Mira")
    await cache.replace_source_people("p1", [_person("u1", "Asha")])
    assert [p.display_name for p in await cache.list_project_people("p1")] == ["Asha", "Mira"]
    await cache.replace_source_people("p1", [])
    people = await cache.list_project_people("p1")
    assert [(p.display_name, p.origin) for p in people] == [("Mira", "local")]


async def test_add_local_person_refuses_case_insensitive_duplicate(cache: UnifiedCache) -> None:
    await cache.add_local_person("p1", "Mira")
    with pytest.raises(ConflictError):
        await cache.add_local_person("p1", "mira")


async def test_remove_local_person_missing_is_not_found(cache: UnifiedCache) -> None:
    with pytest.raises(NotFoundError):
        await cache.remove_local_person("p1", "Nobody")


async def test_list_items_mentioning_after_replace(cache: UnifiedCache) -> None:
    await cache.replace_item_mentions("i1", {"u1"})
    await cache.replace_item_mentions("i1", {"u2"})
    assert await cache.list_items_mentioning("u1") == []
    assert await cache.list_items_mentioning("u2") == ["i1"]


async def test_purge_removes_mentions_with_item(cache: UnifiedCache) -> None:
    item_id = await cache.upsert_item(
        id="i1", source="local", external_id="i1", title="Note", archived=True
    )
    await cache.replace_item_mentions(item_id, {"u1"})
    deleted, _skipped, _files = await cache.delete_archived_items([item_id])
    assert deleted == [item_id]
    assert await cache.list_items_mentioning("u1") == []


@pytest.mark.sqlite_only(
    reason="upgrades a database made by an older SQLite schema; Postgres starts at the baseline"
)
async def test_migration_seeds_local_people_from_assignees(tmp_path: Path) -> None:
    older = tmp_path / "older"
    older.mkdir()
    for sql in _MIGRATIONS_DIR.glob("*.sql"):
        if int(sql.stem.split("_", 1)[0]) <= 45:
            shutil.copy(sql, older / sql.name)

    class _At45(UnifiedCache):
        _MIGRATIONS_DIR = older

    db = str(tmp_path / "notes.db")
    old = _At45(path=db)
    await old.open()
    try:
        await old.migrate()
        await old.upsert_project(id="pl", source="local", external_id=None, name="Home")
        await old.upsert_project(id="pg", source="github", external_id="o/r", name="o/r")
    finally:
        await old.close()
    # Rows written as a version-45 server wrote them (today's upsert also fills item_mentions).
    with sqlite3.connect(db) as raw:
        for item_id, source, project in (("a", "local", "pl"), ("b", "github", "pg")):
            raw.execute(
                "INSERT INTO items (id, source, external_id, title, body, project_id, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, '', ?, '2026-12-01T00:00:00+00:00', "
                "'2026-12-01T00:00:00+00:00')",
                (item_id, source, item_id, item_id.upper(), project),
            )
        raw.executemany(
            "INSERT INTO item_assignees (item_id, assignee, set_at) "
            "VALUES (?, ?, '2026-12-01T00:00:00+00:00')",
            [("a", "Mira"), ("b", "octo")],
        )

    new = make_cache(db)
    await new.open()
    try:
        await new.migrate()
        seeded = await new.list_project_people("pl")
        assert [(p.person_id, p.origin) for p in seeded] == [("Mira", "local")]
        assert await new.list_project_people("pg") == []
    finally:
        await new.close()


@pytest.mark.sqlite_only(
    reason="upgrades a database made by an older SQLite schema; Postgres starts at the baseline"
)
async def test_migration_drops_synced_overrides_and_indexes_cached_mentions(tmp_path: Path) -> None:
    older = tmp_path / "older"
    older.mkdir()
    for sql in _MIGRATIONS_DIR.glob("*.sql"):
        if int(sql.stem.split("_", 1)[0]) <= 46:
            shutil.copy(sql, older / sql.name)

    class _At46(UnifiedCache):
        _MIGRATIONS_DIR = older

    db = str(tmp_path / "notes.db")
    old = _At46(path=db)
    await old.open()
    try:
        await old.migrate()
        await old.upsert_project(id="pl", source="local", external_id=None, name="Home")
        await old.upsert_project(id="pg", source="github", external_id="o/r", name="o/r")
    finally:
        await old.close()
    # Rows as a version-46 server wrote them: bodies not indexed, a free-text synced override.
    with sqlite3.connect(db) as raw:
        for item_id, source, project, body in (
            ("a", "local", "pl", "ask @[Mira](person:Mira)"),
            ("b", "github", "pg", "thanks @octo"),
        ):
            raw.execute(
                "INSERT INTO items (id, source, external_id, title, body, project_id, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, '2026-12-01T00:00:00+00:00', "
                "'2026-12-01T00:00:00+00:00')",
                (item_id, source, item_id, item_id.upper(), body, project),
            )
        raw.executemany(
            "INSERT INTO item_assignees (item_id, assignee, set_at) "
            "VALUES (?, ?, '2026-12-01T00:00:00+00:00')",
            [("a", "Mira"), ("b", "typed name")],
        )

    new = make_cache(db)
    await new.open()
    try:
        await new.migrate()
        assert await new.list_items_mentioning("Mira") == ["a"]
        assert await new.list_items_mentioning("octo") == ["b"]
        assert (await new.get_item_row("a") or {}).get("local_assignee") == "Mira"
        assert (await new.get_item_row("b") or {}).get("local_assignee") is None
    finally:
        await new.close()
