"""``notesmcp db copy``: every table from one database to another, verified by counts (US-4)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ConfigError, ValidationError
from notesmcp.storage.contract import Backend
from notesmcp.storage.copy import DERIVED_TABLES, CopyReport, copy_database
from tests.databases import fresh_postgres_dsn, make_postgres_cache, make_sqlite_cache

# Every table with rows a user would miss: items with a parent, tags, a project, a dependency,
# the change log (an identity key), a webhook and its attempts, an API key hash, settings.
_SEED = [
    "INSERT INTO projects (id, source, external_id, name, created_at, updated_at) "
    "VALUES ('p1', 'local', NULL, 'Home', '2026-01-01', '2026-01-01')",
    "INSERT INTO items (id, source, external_id, title, body, is_task, project_id, raw_payload, "
    "created_at, updated_at) VALUES ('i1', 'local', NULL, 'Pay rent', 'by the 5th', 1, 'p1', "
    "'{\"state\": \"Active\"}', '2026-01-02', '2026-01-02')",
    "INSERT INTO items (id, source, external_id, title, body, is_task, parent_item_id, "
    "created_at, updated_at) VALUES ('i0', 'local', NULL, 'Child first', '', 1, 'i1', "
    "'2026-01-03', '2026-01-03')",
    "INSERT INTO tags (id, name) VALUES ('t1', 'home')",
    "INSERT INTO item_tags (item_id, tag_id) VALUES ('i1', 't1')",
    "INSERT INTO dependencies (blocker_id, blocked_id) VALUES ('i1', 'i0')",
    "INSERT INTO app_settings (key, value, updated_at) "
    "VALUES ('job_last_run:x', '1', '2026-01-05')",
]


async def _opened(cache: UnifiedCache) -> UnifiedCache:
    await cache.open()
    await cache.migrate()
    return cache


async def _log_change(cache: UnifiedCache, request_id: str) -> None:
    await cache.record_item_change(
        item_id="i1",
        op="update",
        actor_prefix="key00001",
        actor_label="laptop",
        request_id=request_id,
        by_agent=False,
        diff={"title": ["a", "b"]},
    )


async def _seeded(cache: UnifiedCache) -> UnifiedCache:
    await _opened(cache)
    for sql in _SEED:
        await cache._db.execute(sql)
    for n in range(3):
        await _log_change(cache, f"r{n}")
    await cache._db.execute(
        "INSERT INTO api_keys (prefix, secret_sha256, label, created_at) "
        "VALUES ('key00001', ?, 'laptop', '2026-01-06')",
        (bytes(range(32)),),
    )
    return cache


@pytest.fixture
async def postgres_dsn(postgres_container: Any) -> str:
    return await fresh_postgres_dsn(postgres_container)


@pytest.fixture
async def sqlite_source(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    cache = await _seeded(make_sqlite_cache(tmp_path / "source.db"))
    yield cache
    await cache.close()


@pytest.fixture
async def postgres_target(postgres_dsn: str) -> AsyncIterator[UnifiedCache]:
    cache = await _opened(make_postgres_cache(postgres_dsn))
    yield cache
    await cache.close()


def _never_asked(rows: int) -> bool:
    raise AssertionError(f"asked to replace {rows} rows")


async def _tables(cache: UnifiedCache) -> dict[str, list[tuple[Any, ...]]]:
    """Every copied table's rows, ordered by every column, values in a comparable form."""
    db = cache._db
    if db.backend is Backend.SQLITE:
        names = [
            r[0]
            for r in await db.fetch_all(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
    else:
        names = [
            r[0]
            for r in await db.fetch_all(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
            )
        ]
    found: dict[str, list[tuple[Any, ...]]] = {}
    for name in sorted(names):
        if name.startswith("items_search") or name in DERIVED_TABLES:
            continue
        rows = await db.fetch_all(f"SELECT * FROM {name}")
        found[name] = sorted(
            (tuple(bytes(v) if isinstance(v, memoryview) else v for v in r) for r in rows),
            key=repr,
        )
    return found


async def test_sqlite_to_postgres_and_back_keeps_every_row(
    sqlite_source: UnifiedCache, postgres_target: UnifiedCache, tmp_path: Path
) -> None:
    there = await copy_database(
        sqlite_source._db, postgres_target._db, force=False, confirm=_never_asked
    )
    back_cache = await _opened(make_sqlite_cache(tmp_path / "back.db"))
    try:
        back = await copy_database(
            postgres_target._db, back_cache._db, force=False, confirm=_never_asked
        )
        assert there.ok and back.ok
        assert ("items", 2, 2) in there.tables and ("item_changes", 3, 3) in back.tables
        assert await _tables(back_cache) == await _tables(sqlite_source)
    finally:
        await back_cache.close()


async def test_a_target_that_holds_rows_is_refused_without_force(
    sqlite_source: UnifiedCache, postgres_target: UnifiedCache
) -> None:
    await postgres_target._db.execute("INSERT INTO tags (id, name) VALUES ('old', 'kept')")
    with pytest.raises(ValidationError, match=r"already holds 1 row.*--force"):
        await copy_database(
            sqlite_source._db, postgres_target._db, force=False, confirm=_never_asked
        )
    assert await postgres_target._db.fetch_all("SELECT id FROM tags") == [("old",)]


async def test_force_names_the_row_count_and_replaces_the_target(
    sqlite_source: UnifiedCache, postgres_target: UnifiedCache
) -> None:
    await postgres_target._db.execute("INSERT INTO tags (id, name) VALUES ('old', 'gone')")
    asked: list[int] = []
    report = await copy_database(
        sqlite_source._db,
        postgres_target._db,
        force=True,
        confirm=lambda n: asked.append(n) or True,
    )
    assert asked == [1] and report.ok
    assert [tuple(r) for r in await postgres_target._db.fetch_all("SELECT id FROM tags")] == [
        ("t1",)
    ]


async def test_force_declined_changes_nothing(
    sqlite_source: UnifiedCache, postgres_target: UnifiedCache
) -> None:
    await postgres_target._db.execute("INSERT INTO tags (id, name) VALUES ('old', 'kept')")
    with pytest.raises(ValidationError, match="cancelled"):
        await copy_database(
            sqlite_source._db, postgres_target._db, force=True, confirm=lambda n: False
        )
    assert [tuple(r) for r in await postgres_target._db.fetch_all("SELECT id FROM tags")] == [
        ("old",)
    ]


async def test_different_schema_versions_are_refused(
    sqlite_source: UnifiedCache, postgres_target: UnifiedCache
) -> None:
    await sqlite_source._db.execute(
        "DELETE FROM _schema_version WHERE version = (SELECT MAX(version) FROM _schema_version)"
    )
    with pytest.raises(ConfigError, match="schema"):
        await copy_database(
            sqlite_source._db, postgres_target._db, force=False, confirm=_never_asked
        )
    assert await postgres_target._db.fetch_one("SELECT COUNT(*) FROM items") == (0,)


async def test_search_is_rebuilt_and_the_change_log_keeps_counting(
    sqlite_source: UnifiedCache, postgres_target: UnifiedCache
) -> None:
    report = await copy_database(
        sqlite_source._db, postgres_target._db, force=False, confirm=_never_asked
    )
    assert not {name for name, _, _ in report.tables} & {*DERIVED_TABLES, "items_search"}
    assert [r["id"] for r in await postgres_target.search_item_rows("rent")] == ["i1"]
    await _log_change(postgres_target, "after-the-copy")
    # Without the identity reset the new row would take id 1 again and fail as a duplicate.
    ids = [r[0] for r in await postgres_target._db.fetch_all("SELECT id FROM item_changes")]
    assert len(set(ids)) == 4


async def test_invalid_json_rows_are_reported_and_copied_as_they_are(
    sqlite_source: UnifiedCache, postgres_target: UnifiedCache
) -> None:
    await sqlite_source._db.execute("UPDATE items SET raw_payload = 'not json' WHERE id = 'i0'")
    report = await copy_database(
        sqlite_source._db, postgres_target._db, force=False, confirm=_never_asked
    )
    assert report.invalid_json == [("items", "i0")] and report.ok
    row = await postgres_target._db.fetch_one("SELECT raw_payload FROM items WHERE id = 'i0'")
    assert row is not None and row[0] == "not json"


async def test_a_count_that_does_not_match_fails_the_report(
    sqlite_source: UnifiedCache, tmp_path: Path
) -> None:
    target = await _opened(make_sqlite_cache(tmp_path / "lossy.db"))
    try:
        # A target that drops what it is given, as a broken trigger or a full disk might.
        await target._db.execute(
            "CREATE TRIGGER lose_settings AFTER INSERT ON app_settings BEGIN "
            "DELETE FROM app_settings WHERE key = NEW.key; END"
        )
        report = await copy_database(
            sqlite_source._db, target._db, force=False, confirm=_never_asked
        )
        assert not report.ok
        assert ("app_settings", 1, 0) in report.tables
    finally:
        await target.close()


def test_a_report_is_ok_only_when_every_count_matches() -> None:
    assert CopyReport(tables=[("items", 2, 2)], invalid_json=[]).ok
    assert not CopyReport(tables=[("items", 2, 2), ("tags", 1, 0)], invalid_json=[]).ok


def test_json_columns_are_named_by_convention() -> None:
    from notesmcp.storage.copy import is_json_column

    assert is_json_column("raw_payload") and is_json_column("data_json")
    assert is_json_column("payload") and not is_json_column("title")


async def test_a_copy_stopped_part_way_leaves_the_target_as_it_was(
    sqlite_source: UnifiedCache, tmp_path: Path
) -> None:
    target = await _opened(make_sqlite_cache(tmp_path / "target.db"))
    try:
        await target._db.execute("INSERT INTO tags (id, name) VALUES ('old', 'kept')")
        before = await _tables(target)
        done: list[str] = []

        def stop_after_two(name: str, rows: int) -> None:
            done.append(name)
            if len(done) == 2:
                raise KeyboardInterrupt  # Ctrl-C, a full disk or a refused row, part way

        with pytest.raises(KeyboardInterrupt):
            await copy_database(
                sqlite_source._db,
                target._db,
                force=True,
                confirm=lambda n: True,
                on_table=stop_after_two,
            )
        assert await _tables(target) == before
    finally:
        await target.close()
