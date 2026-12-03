"""Permanent delete of archived items: explicit, emptying, and past retention."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from veloce import TestClient

from notesmcp.aggregator.archive_purge import purge_expired
from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _archived(client: TestClient, title: str = "Old") -> str:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=H).json()[
        "id"
    ]
    client.patch(f"/api/v1/items/{made}", json={"archived": True}, headers=H)
    return str(made)


def _gone(client: TestClient, item: str) -> bool:  # noqa: F811
    return client.get(f"/api/v1/items/{item}", headers=H).status_code == 404


def test_deleting_an_archived_local_item_removes_it_and_what_hangs_off_it(
    client: TestClient,  # noqa: F811
) -> None:
    item = _archived(client)
    other = client.post(
        "/api/v1/items", json={"title": "Keeper", "is_task": True}, headers=H
    ).json()["id"]
    client.post(
        "/api/v1/dependencies/manage",
        json={"action": "add", "blocker_id": other, "blocked_id": item},
        headers=H,
    )
    client.patch(f"/api/v1/items/{item}", json={"pinned": True}, headers=H)
    r = client.post("/api/v1/archive/delete", json={"ids": [item]}, headers=H)
    assert r.status_code == 200 and r.json() == {"deleted": [item], "skipped": []}
    assert _gone(client, item)
    pinned = client.get("/api/v1/queries/find-items", params={"pinned": "true"}, headers=H)
    assert pinned.json()["items"] == []
    assert client.get(f"/api/v1/items/{other}", headers=H).status_code == 200


def test_an_item_that_is_not_archived_is_never_deleted(client: TestClient) -> None:  # noqa: F811
    live = client.post("/api/v1/items", json={"title": "Live", "is_task": True}, headers=H).json()[
        "id"
    ]
    r = client.post("/api/v1/archive/delete", json={"ids": [live]}, headers=H).json()
    assert r["deleted"] == [] and r["skipped"] == [{"id": live, "reason": "not archived"}]
    assert not _gone(client, live)


def test_unknown_ids_are_skipped_not_errors(client: TestClient) -> None:  # noqa: F811
    r = client.post(
        "/api/v1/archive/delete", json={"ids": ["01NOSUCHITEM000000000000"]}, headers=H
    ).json()
    assert r["deleted"] == [] and r["skipped"][0]["reason"] == "not found"


def test_a_synced_archived_item_is_skipped_with_a_reason(client: TestClient) -> None:  # noqa: F811
    cache = client.app.state.service.cache
    asyncio.run(
        cache.upsert_item(
            id="01SYNCED0000000000000000A",
            source="azure",
            external_id="7",
            title="Synced",
            is_task=True,
            archived=True,
        )
    )
    r = client.post(
        "/api/v1/archive/delete", json={"ids": ["01SYNCED0000000000000000A"]}, headers=H
    ).json()
    assert r["deleted"] == [] and "delete it at the source" in r["skipped"][0]["reason"]


def test_an_empty_or_oversized_id_list_is_rejected(client: TestClient) -> None:  # noqa: F811
    assert client.post("/api/v1/archive/delete", json={"ids": []}, headers=H).status_code in {
        400,
        422,
    }
    too_many = [f"id{i}" for i in range(501)]
    assert client.post("/api/v1/archive/delete", json={"ids": too_many}, headers=H).status_code in {
        400,
        422,
    }


def test_emptying_the_archive_needs_the_exact_phrase(client: TestClient) -> None:  # noqa: F811
    item = _archived(client)
    wrong = client.post("/api/v1/archive/empty", json={"confirm": "yes"}, headers=H)
    assert wrong.status_code in {400, 422} and not _gone(client, item)
    ok = client.post("/api/v1/archive/empty", json={"confirm": "EMPTY ARCHIVE"}, headers=H)
    assert ok.status_code == 200 and ok.json()["deleted"] == [item] and _gone(client, item)


def test_a_write_scoped_key_cannot_delete_for_good(client: TestClient) -> None:  # noqa: F811
    item = _archived(client)
    token = asyncio.run(
        ak.mint(client.app.state.service.cache, label="writer", scope="write")
    ).token
    r = client.post(
        "/api/v1/archive/delete",
        json={"ids": [item]},
        headers={**H, "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403 and not _gone(client, item)


def test_deleting_leaves_a_purge_entry_in_the_activity_log(client: TestClient) -> None:  # noqa: F811
    item = _archived(client)
    client.post("/api/v1/archive/delete", json={"ids": [item]}, headers=H)
    events = client.get("/api/v1/activity/feed?limit=20", headers=H).json()["events"]
    assert any(e["op"] == "purge_item" and e["item_id"] == item for e in events)


def test_retention_removes_only_archived_items_older_than_the_window(
    client: TestClient,  # noqa: F811
) -> None:
    svc = client.app.state.service
    old, fresh = _archived(client, "Old"), _archived(client, "Fresh")
    live = client.post("/api/v1/items", json={"title": "Live", "is_task": True}, headers=H).json()[
        "id"
    ]

    async def run() -> int:
        await svc.cache._require_conn().execute(
            "UPDATE items SET updated_at = ? WHERE id = ?",
            ((datetime.now(UTC) - timedelta(days=120)).isoformat(), old),
        )
        return await purge_expired(svc)

    assert asyncio.run(run()) == 1
    assert _gone(client, old) and not _gone(client, fresh) and not _gone(client, live)


def test_retention_of_zero_days_keeps_everything(client: TestClient) -> None:  # noqa: F811
    svc = client.app.state.service
    item = _archived(client)
    object.__setattr__(svc.settings, "archive_retention_days", 0)
    assert asyncio.run(purge_expired(svc, now=datetime.now(UTC) + timedelta(days=999))) == 0
    assert not _gone(client, item)
