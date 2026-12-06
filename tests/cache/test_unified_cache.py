from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from notesmcp.cache.unified import UnifiedCache


@pytest.mark.asyncio
async def test_open_creates_schema(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        tables = await cache.list_tables()
    finally:
        await cache.close()
    assert "items" in tables


@pytest.mark.asyncio
async def test_upsert_item_with_source_and_external_id(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01HXXXX1",
            source="github",
            external_id="42",
            external_url="https://github.com/owner/repo/issues/42",
            title="Hello",
            body="World",
            is_task=True,
            done=False,
            assigned_to_me=True,
        )
        # Second upsert with the same (source, external_id) overwrites
        await cache.upsert_item(
            id="01HXXXX1",
            source="github",
            external_id="42",
            external_url="https://github.com/owner/repo/issues/42",
            title="Hello (renamed)",
            body="World",
            is_task=True,
            done=False,
            assigned_to_me=True,
        )
        rows = await cache.find_item_rows(source="github")
    finally:
        await cache.close()
    assert len(rows) == 1
    assert rows[0]["title"] == "Hello (renamed)"


@pytest.mark.asyncio
async def test_find_items_filters_by_source(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01A",
            source="github",
            external_id="1",
            title="g",
            body="",
            is_task=False,
            done=False,
            assigned_to_me=False,
        )
        await cache.upsert_item(
            id="01B",
            source="notion",
            external_id="2",
            title="n",
            body="",
            is_task=False,
            done=False,
            assigned_to_me=False,
        )
        await cache.upsert_item(
            id="01C",
            source="local",
            external_id=None,
            title="l",
            body="",
            is_task=False,
            done=False,
            assigned_to_me=False,
        )
        gh = await cache.find_item_rows(source="github")
        all_ = await cache.find_item_rows(source=None)
    finally:
        await cache.close()
    assert {r["source"] for r in gh} == {"github"}
    assert {r["source"] for r in all_} == {"github", "notion", "local"}


@pytest.mark.asyncio
async def test_assigned_to_me_indexed_query(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01A",
            source="github",
            external_id="1",
            title="mine",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=True,
        )
        await cache.upsert_item(
            id="01B",
            source="github",
            external_id="2",
            title="other",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
        )
        mine = await cache.find_item_rows(source=None, assigned_to_me=True)
    finally:
        await cache.close()
    assert [r["title"] for r in mine] == ["mine"]


@pytest.mark.asyncio
async def test_local_item_re_upsert_overwrites(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="local-1",
            source="local",
            external_id=None,
            title="v1",
            body="",
            is_task=False,
            done=False,
            assigned_to_me=False,
        )
        await cache.upsert_item(
            id="local-1",
            source="local",
            external_id=None,
            title="v2",
            body="",
            is_task=False,
            done=False,
            assigned_to_me=False,
        )
        rows = await cache.find_item_rows(source="local")
    finally:
        await cache.close()
    assert len(rows) == 1
    assert rows[0]["title"] == "v2"


@pytest.mark.asyncio
async def test_migrate_is_idempotent(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        async with cache._conn.execute("SELECT COUNT(*) FROM _schema_version") as cur:  # type: ignore[union-attr]
            (count_after_first,) = await cur.fetchone()  # type: ignore[misc]
    except Exception:
        await cache.close()
        raise
    # Calling migrate() a second time must not raise and must not duplicate rows.
    await cache.migrate()
    try:
        async with cache._conn.execute("SELECT COUNT(*) FROM _schema_version") as cur:  # type: ignore[union-attr]
            (count_after_second,) = await cur.fetchone()  # type: ignore[misc]
    finally:
        await cache.close()
    assert count_after_second == count_after_first


@pytest.mark.asyncio
async def test_projects_table_with_source_column(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_project(
            id="01PA",
            source="github",
            external_id="owner/repo",
            name="owner/repo",
            archived=False,
        )
        await cache.upsert_project(
            id="01PB",
            source="local",
            external_id=None,
            name="Personal",
            archived=False,
        )
        rows = await cache.list_project_rows(source=None)
    finally:
        await cache.close()
    assert {r["source"] for r in rows} == {"github", "local"}


@pytest.mark.asyncio
async def test_tags_table_global(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_tag(id="01T1", name="urgent")
        # Idempotent name upsert
        await cache.upsert_tag(id="01T1", name="urgent")
        rows = await cache.list_tag_rows()
    finally:
        await cache.close()
    assert len(rows) == 1
    assert rows[0]["name"] == "urgent"


@pytest.mark.asyncio
async def test_dependencies_table(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01A",
            source="local",
            external_id=None,
            title="a",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
        )
        await cache.upsert_item(
            id="01B",
            source="local",
            external_id=None,
            title="b",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
        )
        await cache.add_dependency(blocker_id="01A", blocked_id="01B")
        blockers = await cache.list_blockers(item_id="01B")
    finally:
        await cache.close()
    assert blockers == ["01A"]


@pytest.mark.asyncio
async def test_find_items_is_task_filter(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01A",
            source="local",
            external_id=None,
            title="task",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
        )
        await cache.upsert_item(
            id="01B",
            source="local",
            external_id=None,
            title="note",
            body="",
            is_task=False,
            done=False,
            assigned_to_me=False,
        )
        tasks = await cache.find_item_rows(is_task=True)
    finally:
        await cache.close()
    assert {r["title"] for r in tasks} == {"task"}


@pytest.mark.asyncio
async def test_find_items_done_filter(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01A",
            source="local",
            external_id=None,
            title="open",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
        )
        await cache.upsert_item(
            id="01B",
            source="local",
            external_id=None,
            title="closed",
            body="",
            is_task=True,
            done=True,
            assigned_to_me=False,
        )
        open_rows = await cache.find_item_rows(done=False)
    finally:
        await cache.close()
    assert {r["title"] for r in open_rows} == {"open"}


@pytest.mark.asyncio
async def test_find_items_due_before_filter(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    now = datetime(2026, 6, 14, 12, 0, tzinfo=UTC)
    try:
        await cache.upsert_item(
            id="01A",
            source="local",
            external_id=None,
            title="overdue",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
            due_at=now - timedelta(days=1),
        )
        await cache.upsert_item(
            id="01B",
            source="local",
            external_id=None,
            title="future",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
            due_at=now + timedelta(days=1),
        )
        rows = await cache.find_item_rows(due_before=now)
    finally:
        await cache.close()
    assert {r["title"] for r in rows} == {"overdue"}


@pytest.mark.asyncio
async def test_find_items_hides_archived_by_default(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01A",
            source="local",
            external_id=None,
            title="live",
            body="",
            is_task=False,
            done=False,
            assigned_to_me=False,
        )
        await cache.upsert_item(
            id="01B",
            source="local",
            external_id=None,
            title="dead",
            body="",
            is_task=False,
            done=False,
            assigned_to_me=False,
            archived=True,
        )
        default_rows = await cache.find_item_rows()
        all_rows = await cache.find_item_rows(include_archived=True)
    finally:
        await cache.close()
    assert {r["title"] for r in default_rows} == {"live"}
    assert {r["title"] for r in all_rows} == {"live", "dead"}


@pytest.mark.asyncio
async def test_find_items_hides_snoozed_by_default(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    future = datetime.now(UTC) + timedelta(days=30)
    try:
        await cache.upsert_item(
            id="01A",
            source="local",
            external_id=None,
            title="awake",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
        )
        await cache.upsert_item(
            id="01B",
            source="local",
            external_id=None,
            title="asleep",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
            snoozed_until=future,
        )
        default_rows = await cache.find_item_rows()
        with_snoozed = await cache.find_item_rows(include_snoozed=True)
    finally:
        await cache.close()
    assert {r["title"] for r in default_rows} == {"awake"}
    assert {r["title"] for r in with_snoozed} == {"awake", "asleep"}


@pytest.mark.asyncio
async def test_find_items_limit_offset_pagination(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    base = datetime(2026, 1, 1, tzinfo=UTC)
    try:
        for i in range(5):
            await cache.upsert_item(
                id=f"01{i}",
                source="local",
                external_id=None,
                title=f"t{i}",
                body="",
                is_task=False,
                done=False,
                assigned_to_me=False,
                created_at=base + timedelta(seconds=i),
                updated_at=base + timedelta(seconds=i),
            )
        page1 = await cache.find_item_rows(limit=2, offset=0)
        page2 = await cache.find_item_rows(limit=2, offset=2)
    finally:
        await cache.close()
    # default order is updated DESC: t4, t3, t2, t1, t0
    assert [r["title"] for r in page1] == ["t4", "t3"]
    assert [r["title"] for r in page2] == ["t2", "t1"]


@pytest.mark.asyncio
async def test_find_items_order_by_due_asc(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    base = datetime(2026, 1, 1, tzinfo=UTC)
    try:
        await cache.upsert_item(
            id="01A",
            source="local",
            external_id=None,
            title="late",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
            due_at=base + timedelta(days=10),
        )
        await cache.upsert_item(
            id="01B",
            source="local",
            external_id=None,
            title="early",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
            due_at=base + timedelta(days=1),
        )
        rows = await cache.find_item_rows(order_by="due", order="asc")
    finally:
        await cache.close()
    assert [r["title"] for r in rows] == ["early", "late"]


@pytest.mark.asyncio
async def test_order_by_due_sorts_by_the_instant_across_offsets(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    plus_five = timezone(timedelta(hours=5))
    # 10:00+05:00 is 05:00 UTC, earlier than 06:00 UTC although its text sorts later.
    dues = {
        "01A": ("utc-six", datetime(2026, 1, 1, 6, tzinfo=UTC)),
        "01B": ("plus-five", datetime(2026, 1, 1, 10, tzinfo=plus_five)),
        "01C": ("none", None),
    }
    try:
        for item_id, (title, due) in dues.items():
            await cache.upsert_item(
                id=item_id,
                source="local",
                external_id=None,
                title=title,
                body="",
                is_task=True,
                done=False,
                assigned_to_me=False,
                due_at=due,
            )
        asc = await cache.find_item_rows(order_by="due", order="asc")
        desc = await cache.find_item_rows(order_by="due", order="desc")
        after_first = await cache.find_item_rows(
            order_by="due", order="asc", after=(dues["01B"][1].isoformat(), "01B")
        )
    finally:
        await cache.close()
    assert [r["title"] for r in asc] == ["none", "plus-five", "utc-six"]
    assert [r["title"] for r in desc] == ["utc-six", "plus-five", "none"]
    assert [r["title"] for r in after_first] == ["utc-six"]


# --- N-003 regression: FTS5 ranked search + safe fallback ------------------


async def _mk_item(cache, *, id_, title, body, source="local"):
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    await cache.upsert_item(
        id=id_,
        source=source,
        external_id=None,
        title=title,
        body=body,
        is_task=False,
        done=False,
        created_at=now,
        updated_at=now,
    )


async def test_search_ranks_title_match_first(tmp_path):
    from notesmcp.cache.unified import UnifiedCache

    cache = UnifiedCache(path=str(tmp_path / "fts.db"))
    await cache.open()
    await cache.migrate()
    try:
        await _mk_item(cache, id_="i1", title="grocery run", body="veloce mentioned once here")
        await _mk_item(cache, id_="i2", title="veloce framework notes", body="details")
        rows = await cache.search_item_rows("veloce")
        assert [r["id"] for r in rows][:2] == ["i2", "i1"], "title match must outrank body"
    finally:
        await cache.close()


async def test_search_fts_syntax_is_literal_not_error(tmp_path):
    from notesmcp.cache.unified import UnifiedCache

    cache = UnifiedCache(path=str(tmp_path / "fts2.db"))
    await cache.open()
    await cache.migrate()
    try:
        await _mk_item(cache, id_="i1", title="near miss", body="NEAR( the station")
        for q in ("NEAR(", '"unbalanced', "title:near", "near AND miss"):
            rows = await cache.search_item_rows(q)  # must not raise
            assert isinstance(rows, list)
        assert [r["id"] for r in await cache.search_item_rows("NEAR(")] == ["i1"]
    finally:
        await cache.close()


async def test_search_update_and_archive_reflected(tmp_path):
    from datetime import UTC, datetime

    from notesmcp.cache.unified import UnifiedCache

    cache = UnifiedCache(path=str(tmp_path / "fts3.db"))
    await cache.open()
    await cache.migrate()
    try:
        await _mk_item(cache, id_="i1", title="alpha", body="one")
        now = datetime.now(UTC)
        await cache.upsert_item(
            id="i1",
            source="local",
            external_id=None,
            title="bravo",
            body="two",
            is_task=False,
            done=False,
            created_at=now,
            updated_at=now,
        )
        assert await cache.search_item_rows("alpha") == []
        assert [r["id"] for r in await cache.search_item_rows("bravo")] == ["i1"]
    finally:
        await cache.close()
