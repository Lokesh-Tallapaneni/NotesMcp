"""Items that came from a provider behave the way the provider owns them (fake-provider rows)."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1"
GH_ID = "01GHSYNC00000000000000001"


def _cache(client: TestClient):  # type: ignore[no-untyped-def]  # noqa: F811
    return client.app.state.service.cache


def _synced_item(client: TestClient, item_id: str = GH_ID, *, tag: str | None = None) -> str:  # noqa: F811
    async def seed() -> None:
        cache = _cache(client)
        await cache.upsert_item(
            id=item_id,
            source="github",
            external_id=f"owner/repo#{item_id[-1]}",
            title="Provider issue",
            is_task=True,
        )
        if tag is not None:
            await cache.upsert_tag(id=f"01TAG{item_id[-6:]}0000000000000000", name=tag)
            row = await cache.get_tag_by_name(tag)
            await cache.add_item_tag(item_id=item_id, tag_id=str(row["id"]))

    asyncio.run(seed())
    return item_id


def _local(client: TestClient, title: str) -> str:  # noqa: F811
    r = client.post(f"{P}/items", json={"title": title, "is_task": True}, headers=H)
    return str(r.json()["id"])


# --- a tag on a synced item belongs to the provider -----------------------------------------


def test_a_tag_used_by_a_synced_item_cannot_be_renamed_here(client: TestClient) -> None:  # noqa: F811
    _synced_item(client, tag="provider-label")
    r = client.post(
        f"{P}/tags/manage",
        json={"action": "rename", "name": "provider-label", "new_name": "other"},
        headers=H,
    )
    assert r.status_code == 422
    assert "synced" in r.text


def test_a_tag_used_only_by_local_items_can_be_renamed(client: TestClient) -> None:  # noqa: F811
    item = _local(client, "mine")
    client.post(f"{P}/tags/add", json={"item_id": item, "tags": ["local-label"]}, headers=H)
    r = client.post(
        f"{P}/tags/manage",
        json={"action": "rename", "name": "local-label", "new_name": "renamed-label"},
        headers=H,
    )
    assert r.status_code == 200


# --- a bulk action reaches local and synced items alike, and does not abort -----------------


def _shared_tag(client: TestClient, local: str, synced: str) -> str:  # noqa: F811
    added = client.post(f"{P}/tags/add", json={"item_id": local, "tags": ["shared"]}, headers=H)
    tag_id = str(added.json()["tag_ids"][0])
    asyncio.run(_cache(client).add_item_tag(item_id=synced, tag_id=tag_id))
    return tag_id


def test_a_bulk_move_over_mixed_items_moves_the_local_one(client: TestClient) -> None:  # noqa: F811
    local = _local(client, "mixed local")
    synced = _synced_item(client)
    tag_id = _shared_tag(client, local, synced)
    project = client.post(f"{P}/projects/create", json={"name": "Dest"}, headers=H).json()["id"]
    r = client.post(
        f"{P}/bulk/apply",
        json={"action": "move", "query": {"tag_ids": [tag_id]}, "project_id": project},
        headers=H,
    )
    assert r.status_code == 200
    assert client.get(f"{P}/items/{local}", headers=H).json()["item"]["project_id"] == project


def test_a_bulk_query_that_matches_nothing_changes_nothing(client: TestClient) -> None:  # noqa: F811
    local = _local(client, "untouched")
    _synced_item(client)
    r = client.post(
        f"{P}/bulk/apply",
        json={"action": "archive", "query": {"tag_ids": ["NO-SUCH-TAG"]}},
        headers=H,
    )
    assert r.status_code == 200
    assert client.get(f"{P}/items/{local}", headers=H).json()["item"]["archived"] is False


# --- pinning a synced item is local-only and does not touch the provider ---------------------


def test_a_synced_item_can_be_pinned_and_unpinned_locally(client: TestClient) -> None:  # noqa: F811
    item = _synced_item(client)
    assert client.post(f"{P}/items/{item}/pin", json={}, headers=H).status_code == 200
    assert item in client.get(f"{P}/pins", headers=H).json()["ids"]
    assert client.post(f"{P}/items/{item}/unpin", json={}, headers=H).status_code == 200
    assert item not in client.get(f"{P}/pins", headers=H).json()["ids"]


def test_pinning_an_unknown_item_is_not_found(client: TestClient) -> None:  # noqa: F811
    assert client.post(f"{P}/items/NOPE/pin", json={}, headers=H).status_code == 404


# --- an upload to a synced item stays on this server ------------------------------------------


def test_an_attachment_on_a_synced_item_is_listed_for_it(
    client: TestClient, tmp_path: Path
) -> None:  # noqa: F811
    client.app.state.service.settings.attachments_path = tmp_path / "files"
    item = _synced_item(client)
    body = {"file_name": "note.txt", "content_base64": base64.b64encode(b"hello").decode()}
    r = client.post(f"{P}/items/{item}/attachments", json=body, headers=H)
    assert r.status_code == 200
    listed = client.get(f"{P}/items/{item}/attachments", headers=H).json()
    assert [a["file_name"] for a in listed["attachments"]] == ["note.txt"]


def test_an_attachment_with_bad_base64_is_refused(client: TestClient, tmp_path: Path) -> None:  # noqa: F811
    client.app.state.service.settings.attachments_path = tmp_path / "files"
    item = _synced_item(client)
    body = {"file_name": "note.txt", "content_base64": "!!!not base64!!!"}
    assert client.post(f"{P}/items/{item}/attachments", json=body, headers=H).status_code == 422
