from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.cache.unified import UnifiedCache


@pytest.mark.asyncio
async def test_get_item_by_external_hit(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01ID1",
            source="github",
            external_id="owner/repo#7",
            title="hit",
            body="",
            is_task=True,
            done=False,
        )
        row = await cache.get_item_by_external(source="github", external_id="owner/repo#7")
    finally:
        await cache.close()
    assert row is not None
    assert row["id"] == "01ID1"
    assert row["title"] == "hit"


@pytest.mark.asyncio
async def test_get_item_by_external_miss(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        row = await cache.get_item_by_external(source="github", external_id="nope")
    finally:
        await cache.close()
    assert row is None


@pytest.mark.asyncio
async def test_get_item_by_external_wrong_source_isolation(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01GH",
            source="github",
            external_id="42",
            title="g",
            body="",
            is_task=True,
            done=False,
        )
        await cache.upsert_item(
            id="01NT",
            source="notion",
            external_id="42",
            title="n",
            body="",
            is_task=True,
            done=False,
        )
        gh_row = await cache.get_item_by_external(source="github", external_id="42")
        nt_row = await cache.get_item_by_external(source="notion", external_id="42")
        other = await cache.get_item_by_external(source="todoist", external_id="42")
    finally:
        await cache.close()
    assert gh_row is not None and gh_row["id"] == "01GH"
    assert nt_row is not None and nt_row["id"] == "01NT"
    assert other is None


@pytest.mark.asyncio
async def test_get_item_by_external_returns_archived_and_snoozed(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    future = datetime.now(UTC) + timedelta(days=7)
    try:
        await cache.upsert_item(
            id="01ARCH",
            source="blob",
            external_id="a",
            title="archived",
            body="",
            is_task=False,
            done=False,
            archived=True,
        )
        await cache.upsert_item(
            id="01SNOOZ",
            source="blob",
            external_id="b",
            title="snoozed",
            body="",
            is_task=True,
            done=False,
            snoozed_until=future,
        )
        archived = await cache.get_item_by_external(source="blob", external_id="a")
        snoozed = await cache.get_item_by_external(source="blob", external_id="b")
    finally:
        await cache.close()
    assert archived is not None and archived["id"] == "01ARCH"
    assert snoozed is not None and snoozed["id"] == "01SNOOZ"


@pytest.mark.asyncio
async def test_get_project_by_external_hit_and_miss(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_project(
            id="01PROJ",
            source="github",
            external_id="owner/repo",
            name="owner/repo",
        )
        hit = await cache.get_project_by_external(source="github", external_id="owner/repo")
        miss = await cache.get_project_by_external(source="github", external_id="other/repo")
        wrong_source = await cache.get_project_by_external(
            source="notion", external_id="owner/repo"
        )
    finally:
        await cache.close()
    assert hit is not None and hit["id"] == "01PROJ"
    assert miss is None
    assert wrong_source is None


@pytest.mark.asyncio
async def test_get_project_by_external_returns_archived(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_project(
            id="01PARCH",
            source="azure",
            external_id="org/proj",
            name="proj",
            archived=True,
        )
        row = await cache.get_project_by_external(source="azure", external_id="org/proj")
    finally:
        await cache.close()
    assert row is not None and row["id"] == "01PARCH"


async def test_items_by_external_ids_answers_one_source_in_chunks(tmp_path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        for n in range(501):
            await cache.upsert_item(
                id=f"01G{n:04d}", source="github", external_id=f"e{n}", title="t"
            )
        await cache.upsert_item(id="01T0001", source="todoist", external_id="e0", title="other")
        wanted = [f"e{n}" for n in range(501)] + ["missing"]
        found = await cache.get_items_by_external_ids(source="github", external_ids=wanted)
    finally:
        await cache.close()
    assert sorted(found) == sorted(f"e{n}" for n in range(501))
    assert found["e0"]["id"] == "01G0000"
    assert found["e500"]["source"] == "github"
