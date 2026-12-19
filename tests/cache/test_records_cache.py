"""The records tables and the cache mixin that owns their SQL."""

from __future__ import annotations

import json
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ConflictError
from tests.databases import make_cache

PROJECT = "proj1"


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _type(
    cache: UnifiedCache, name: str = "Company", project: str = PROJECT
) -> dict[str, Any]:
    return await cache.records.create_record_type(
        project_id=project,
        name=name,
        purpose="p",
        schema_json=json.dumps({"name": name}),
        summary_fields=["name"],
        key_fields=["name"],
        mode="enforce",
        author="tester",
    )


async def _record(
    cache: UnifiedCache, type_id: str, data: dict[str, Any], key: str | None = None
) -> dict[str, Any]:
    return await cache.records.insert_record(
        type_id=type_id,
        project_id=PROJECT,
        data_json=json.dumps(data),
        key_norm=key,
        author="tester",
        validated_version=1,
    )


@pytest.mark.sqlite_only(
    reason="reads SQLite's catalog; the schema parity test checks Postgres has the same schema"
)
async def test_migration_creates_the_record_tables(cache: UnifiedCache) -> None:
    conn = cache._require_conn()
    async with conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'") as cur:
        names = {row["name"] async for row in cur}
    expected = {
        "record_types",
        "record_type_versions",
        "records",
        "record_refs",
        "record_item_links",
    }
    assert expected <= names


async def test_type_names_are_unique_per_project_case_insensitively(cache: UnifiedCache) -> None:
    first = await _type(cache, "Company")
    with pytest.raises(ConflictError):
        await _type(cache, "company")
    await _type(cache, "Company", project="other")
    await cache.records.set_record_type_archived(first["id"], True)
    await _type(cache, "company")
    assert (await cache.records.find_record_type(PROJECT, "COMPANY")) is not None


async def test_find_record_type_returns_none_for_an_unknown_name(cache: UnifiedCache) -> None:
    assert await cache.records.find_record_type(PROJECT, "Nope") is None


async def test_list_record_types_hides_archived_unless_asked(cache: UnifiedCache) -> None:
    kept = await _type(cache, "Job")
    gone = await _type(cache, "Company")
    await cache.records.set_record_type_archived(gone["id"], True)
    assert [t["id"] for t in await cache.records.list_record_types(PROJECT)] == [kept["id"]]
    both = await cache.records.list_record_types(PROJECT, include_archived=True)
    assert {t["id"] for t in both} == {kept["id"], gone["id"]}


async def test_update_record_type_bumps_version_and_writes_history(cache: UnifiedCache) -> None:
    made = await _type(cache)
    assert made["version"] == 1
    updated = await cache.records.update_record_type(
        made["id"],
        schema_json=json.dumps({"name": "Company", "v": 2}),
        summary_fields=["name"],
        key_fields=[],
        mode="report",
        summary="Added website",
        author="tester",
    )
    assert updated["version"] == 2 and updated["mode"] == "report" and updated["key_fields"] == []
    conn = cache._require_conn()
    async with conn.execute(
        "SELECT version, summary FROM record_type_versions WHERE type_id = ? ORDER BY version",
        (made["id"],),
    ) as cur:
        rows = [(row["version"], row["summary"]) async for row in cur]
    assert rows == [(1, "Created"), (2, "Added website")]


async def test_record_key_is_unique_even_for_archived_records(cache: UnifiedCache) -> None:
    kind = await _type(cache)
    first = await _record(cache, kind["id"], {"name": "Google"}, key="google")
    with pytest.raises(ConflictError):
        await _record(cache, kind["id"], {"name": "GOOGLE"}, key="google")
    await cache.records.set_record_archived(first["id"], True)
    with pytest.raises(ConflictError):
        await _record(cache, kind["id"], {"name": "Google"}, key="google")
    await _record(cache, kind["id"], {"name": "A"}, key=None)
    await _record(cache, kind["id"], {"name": "B"}, key=None)


async def test_find_record_by_key_returns_archived_rows_too(cache: UnifiedCache) -> None:
    kind = await _type(cache)
    made = await _record(cache, kind["id"], {"name": "Google"}, key="google")
    await cache.records.set_record_archived(made["id"], True)
    found = await cache.records.find_record_by_key(kind["id"], "google")
    assert found is not None and found["id"] == made["id"] and found["archived"] is True
    assert await cache.records.find_record_by_key(kind["id"], "nope") is None


async def test_update_record_changes_data_and_key(cache: UnifiedCache) -> None:
    kind = await _type(cache)
    made = await _record(cache, kind["id"], {"name": "Google"}, key="google")
    changed = await cache.records.update_record(
        made["id"],
        data_json=json.dumps({"name": "Alphabet"}),
        key_norm="alphabet",
        validated_version=2,
    )
    assert changed["data"] == {"name": "Alphabet"} and changed["validated_version"] == 2
    assert (await cache.records.get_record(made["id"]))["key_norm"] == "alphabet"


async def test_list_records_filters_sorts_and_counts(cache: UnifiedCache) -> None:
    kind = await _type(cache)
    for index, (title, rank) in enumerate([("alpha one", 3), ("beta", 1), ("alpha two", 2)]):
        await _record(cache, kind["id"], {"title": title, "rank": rank}, key=f"k{index}")
    rows, total = await cache.records.list_records(
        kind["id"],
        filters=[("title", "contains", "ALPHA")],
        sort=("rank", True),
        limit=1,
        offset=0,
        include_archived=False,
    )
    assert total == 2 and [r["data"]["title"] for r in rows] == ["alpha one"]
    rows, total = await cache.records.list_records(
        kind["id"],
        filters=[("rank", "gt", 1)],
        sort=("rank", False),
        limit=10,
        offset=0,
        include_archived=False,
    )
    assert [r["data"]["rank"] for r in rows] == [2, 3] and total == 2
    rows, _ = await cache.records.list_records(
        kind["id"],
        filters=[("title", "eq", "beta"), ("rank", "lte", 1)],
        sort=None,
        limit=10,
        offset=0,
        include_archived=False,
    )
    assert [r["data"]["title"] for r in rows] == ["beta"]


async def test_list_records_hides_archived_unless_asked(cache: UnifiedCache) -> None:
    kind = await _type(cache)
    made = await _record(cache, kind["id"], {"title": "x"})
    await cache.records.set_record_archived(made["id"], True)
    args = {"filters": [], "sort": None, "limit": 10, "offset": 0}
    assert (await cache.records.list_records(kind["id"], include_archived=False, **args))[1] == 0
    assert (await cache.records.list_records(kind["id"], include_archived=True, **args))[1] == 1


async def test_list_records_binds_the_field_name(cache: UnifiedCache) -> None:
    kind = await _type(cache)
    await _record(cache, kind["id"], {"title": "x"})
    rows, total = await cache.records.list_records(
        kind["id"],
        filters=[("x') OR 1=1 --", "eq", "y")],
        sort=("x') --", False),
        limit=10,
        offset=0,
        include_archived=False,
    )
    assert rows == [] and total == 0


async def test_replace_record_refs_and_referrers(cache: UnifiedCache) -> None:
    company_type = await _type(cache, "Company")
    job_type = await _type(cache, "Job")
    company = await _record(cache, company_type["id"], {"name": "A"})
    job = await _record(cache, job_type["id"], {"title": "t"})
    await cache.records.replace_record_refs(job["id"], [("company", company["id"])])
    await cache.records.replace_record_refs(job["id"], [("company", company["id"])])
    rows, total = await cache.records.list_referrers(company["id"], limit=10)
    assert total == 1
    assert rows[0] == {"record_id": job["id"], "field": "company", "type_id": job_type["id"]}
    counts = await cache.records.count_referrers_by_field(company["id"])
    assert counts == [{"type_id": job_type["id"], "field": "company", "count": 1}]
    await cache.records.replace_record_refs(job["id"], [])
    assert (await cache.records.list_referrers(company["id"], limit=10))[1] == 0


async def test_count_records_counts_active_records_per_type(cache: UnifiedCache) -> None:
    kind = await _type(cache)
    await _record(cache, kind["id"], {"n": 1})
    gone = await _record(cache, kind["id"], {"n": 2})
    await cache.records.set_record_archived(gone["id"], True)
    assert await cache.records.count_records(PROJECT) == {kind["id"]: 1}


async def test_delete_record_removes_it_and_its_refs(cache: UnifiedCache) -> None:
    kind = await _type(cache)
    made = await _record(cache, kind["id"], {"n": 1})
    await cache.records.replace_record_refs(made["id"], [("x", "target")])
    await cache.records.delete_record(made["id"])
    assert await cache.records.get_record(made["id"]) is None
    assert (await cache.records.list_referrers("target", limit=10))[1] == 0


async def test_deleting_an_item_removes_its_record_links(cache: UnifiedCache) -> None:
    kind = await _type(cache)
    made = await _record(cache, kind["id"], {"n": 1})
    await cache.upsert_item(
        id="ITEM1",
        source="local",
        external_id=None,
        title="note",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )
    await cache.records.link_record_item(made["id"], "ITEM1", "related_to")
    await cache.records.link_record_item(made["id"], "ITEM1", "related_to")
    links = await cache.records.list_record_item_links(made["id"])
    assert [(row["item_id"], row["link_type"]) for row in links] == [("ITEM1", "related_to")]
    await cache._require_conn().execute("DELETE FROM items WHERE id = ?", ("ITEM1",))
    assert await cache.records.list_record_item_links(made["id"]) == []


async def test_unlink_record_item_removes_one_link(cache: UnifiedCache) -> None:
    kind = await _type(cache)
    made = await _record(cache, kind["id"], {"n": 1})
    await cache.upsert_item(
        id="ITEM2",
        source="local",
        external_id=None,
        title="note",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )
    await cache.records.link_record_item(made["id"], "ITEM2", "related_to")
    await cache.records.unlink_record_item(made["id"], "ITEM2", "related_to")
    assert await cache.records.list_record_item_links(made["id"]) == []
