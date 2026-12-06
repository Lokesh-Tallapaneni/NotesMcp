"""A synced item's assignee shows on every list, and a local assignee counts when grouping."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.providers.item_meta import ItemMeta, Person
from tests.web.conftest import client  # noqa: F401

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "notesmcp"
SYNCED = "01AZURE00000000000000000A"


def _seed(client: TestClient, payload: str | None) -> None:  # noqa: F811
    cache = client.app.state.service.cache
    asyncio.run(
        cache.upsert_item(
            id=SYNCED, source="azure", external_id="1", title="Wallets", is_task=True,
            raw_payload=payload,
        )
    )  # fmt: skip


def _meta(display: str | None, unique: str | None) -> str:
    return json.dumps(ItemMeta(assignee=Person(display_name=display, unique_name=unique)).payload())


def test_the_tasks_view_shows_a_synced_assignee(client: TestClient) -> None:  # noqa: F811
    _seed(client, _meta("Ann Lee", "ann@example.com"))
    rows = client.get("/api/ui/tasks/view").json()["items"]
    assert [r["assignee"] for r in rows] == ["Ann Lee"]


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (_meta(None, "ann@example.com"), "ann@example.com"),
        (_meta("", "ann@example.com"), "ann@example.com"),
        ("not json", None),
        (None, None),
    ],
)
def test_the_synced_assignee_falls_back_to_the_unique_name(
    client: TestClient,  # noqa: F811
    payload: str | None,
    expected: str | None,
) -> None:
    _seed(client, payload)
    item = client.get(f"/api/v1/items/{SYNCED}").json()["item"]
    assert item.get("assignee") == expected


def test_grouping_by_assignee_counts_a_local_assignee(client: TestClient) -> None:  # noqa: F811
    local = client.post("/api/v1/items", json={"title": "Local", "is_task": True}).json()["id"]
    assert client.patch(f"/api/v1/items/{local}", json={"assignee": "sam"}).status_code == 200
    _seed(client, _meta("Ann Lee", None))
    rows = client.get("/api/v1/queries/summarize?group_by=assignee").json()["rows"]
    assert sorted((r["group"][0], r["count"]) for r in rows) == [("Ann Lee", 1), ("sam", 1)]


def test_cache_sql_reads_only_the_item_meta_payload_paths() -> None:
    allowed = {"$.assignee.displayName", "$.assignee.uniqueName", "$.state", "$.work_item_type"}
    found: dict[str, set[str]] = {}
    for path in [*(PACKAGE / "cache").rglob("*.py"), *(PACKAGE / "cache").rglob("*.sql")]:
        text = path.read_text(encoding="utf-8")
        for key in re.findall(r"json_extract\([^,]*raw_payload, '([^']+)'\)", text):
            found.setdefault(key, set()).add(path.name)
    assert found and set(found) <= allowed, found
