"""Record search reads each record's text values from search_text before parsing its JSON."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "notes.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _record(cache: UnifiedCache, data: dict[str, object]) -> tuple[str, str]:
    kind = await cache.records.create_record_type(
        project_id="p", name="Company", purpose="p", schema_json=json.dumps({"name": "Company"}),
        summary_fields=["name"], key_fields=["name"], mode="enforce", author="tester",
    )  # fmt: skip
    record = await cache.records.insert_record(
        type_id=kind["id"], project_id="p", data_json=json.dumps(data), key_norm=None,
        author="tester", validated_version=1,
    )  # fmt: skip
    return str(kind["id"]), str(record["id"])


async def _search_text(cache: UnifiedCache, record_id: str) -> set[str]:
    row = await cache._db.fetch_one(
        "SELECT text FROM record_search_text WHERE record_id = ?", (record_id,)
    )
    assert row is not None
    return set(str(row["text"]).split("\n")) - {""}


async def _found(cache: UnifiedCache, type_id: str, words: str, names: list[str]) -> int:
    _, total = await cache.records.list_records(
        type_id, filters=[], sort=None, limit=10, include_archived=False, search=(words, names)
    )
    return total


async def test_search_text_holds_the_text_values_and_follows_edits(cache: UnifiedCache) -> None:
    type_id, record_id = await _record(cache, {"name": "Acme Ltd", "size": 12, "note": "Brick"})
    assert await _search_text(cache, record_id) == {"Acme Ltd", "Brick"}
    await cache.records.update_record_data({record_id: json.dumps({"name": "Globex"})}, ())
    assert await _search_text(cache, record_id) == {"Globex"}
    assert await _found(cache, type_id, "globex", ["name"]) == 1
    assert await _found(cache, type_id, "acme", ["name"]) == 0


async def test_a_word_only_in_another_field_still_does_not_match(cache: UnifiedCache) -> None:
    type_id, _ = await _record(cache, {"name": "Acme Ltd", "note": "Brick works"})
    assert await _found(cache, type_id, "brick", ["name"]) == 0
    assert await _found(cache, type_id, "BRICK -acme", ["name", "note"]) == 0
    assert await _found(cache, type_id, "brick acme", ["name", "note"]) == 1


async def test_deleting_a_record_drops_its_text(cache: UnifiedCache) -> None:
    _, record_id = await _record(cache, {"name": "Acme"})
    await cache.records.delete_record(record_id)
    row = await cache._db.fetch_one(
        "SELECT COUNT(*) AS n FROM record_search_text WHERE record_id = ?", (record_id,)
    )
    assert row is not None and row["n"] == 0
