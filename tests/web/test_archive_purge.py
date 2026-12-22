"""Permanent delete of archived items: explicit, emptying, and past retention."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from veloce import TestClient

from notesmcp.aggregator.archive_purge import purge_expired
from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
PURGE = "/api/v1/archive/purge"


def _purge(client: TestClient, ids: list[str]):  # noqa: F811
    return client.post(PURGE, json={"ids": ids}, headers=H)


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
        "/api/v1/links",
        json={"from_item_id": other, "to_item_id": item, "link_type": "blocks"},
        headers=H,
    )
    client.patch(f"/api/v1/items/{item}", json={"pinned": True}, headers=H)
    r = _purge(client, [item])
    assert r.status_code == 200 and r.json() == {"deleted": [item], "skipped": []}
    assert _gone(client, item)
    pinned = client.get("/api/v1/queries/find-items", params={"pinned": "true"}, headers=H)
    assert pinned.json()["items"] == []
    assert client.get(f"/api/v1/items/{other}", headers=H).status_code == 200


def test_an_item_that_is_not_archived_is_never_deleted(client: TestClient) -> None:  # noqa: F811
    live = client.post("/api/v1/items", json={"title": "Live", "is_task": True}, headers=H).json()[
        "id"
    ]
    r = _purge(client, [live]).json()
    assert r["deleted"] == [] and r["skipped"] == [{"id": live, "reason": "not archived"}]
    assert not _gone(client, live)


def test_unknown_ids_are_skipped_not_errors(client: TestClient) -> None:  # noqa: F811
    r = _purge(client, ["01NOSUCHITEM000000000000"]).json()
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
    r = _purge(client, ["01SYNCED0000000000000000A"]).json()
    assert r["deleted"] == [] and "delete it at the source" in r["skipped"][0]["reason"]


def test_an_empty_or_oversized_id_list_is_rejected(client: TestClient) -> None:  # noqa: F811
    assert _purge(client, []).status_code == 422
    assert client.post(PURGE, json={}, headers=H).status_code == 422
    assert _purge(client, [f"id{i}" for i in range(501)]).status_code == 422


def test_five_hundred_ids_travel_in_the_body_not_the_url(client: TestClient) -> None:  # noqa: F811
    # 500 ids in a query string made a 15 KB request line, over nginx's default 8 KB buffer.
    item = _archived(client)
    ids = [item] + [f"01NOSUCHITEM{i:014d}" for i in range(499)]
    r = _purge(client, ids)
    assert r.status_code == 200 and r.json()["deleted"] == [item]
    assert len(r.json()["skipped"]) == 499


def test_the_old_delete_by_query_is_gone(client: TestClient) -> None:  # noqa: F811
    item = _archived(client)
    assert client.delete(f"/api/v1/archive/items?ids={item}", headers=H).status_code == 404
    assert not _gone(client, item)


def test_emptying_the_archive_needs_the_exact_phrase(client: TestClient) -> None:  # noqa: F811
    item = _archived(client)
    wrong = client.post("/api/v1/archive/purge", json={"all": True, "confirm": "yes"}, headers=H)
    assert wrong.status_code in {400, 422} and not _gone(client, item)
    ok = client.post(
        "/api/v1/archive/purge", json={"all": True, "confirm": "EMPTY ARCHIVE"}, headers=H
    )
    assert ok.status_code == 200 and ok.json()["deleted"] == [item] and _gone(client, item)


def test_a_write_scoped_key_cannot_delete_for_good(client: TestClient) -> None:  # noqa: F811
    item = _archived(client)
    token = asyncio.run(
        ak.mint(client.app.state.service.cache, label="writer", scope="write")
    ).token
    r = client.post(PURGE, json={"ids": [item]}, headers={**H, "Authorization": f"Bearer {token}"})
    assert r.status_code == 403 and not _gone(client, item)


def test_deleting_leaves_a_purge_entry_in_the_activity_log(client: TestClient) -> None:  # noqa: F811
    item = _archived(client)
    _purge(client, [item])
    events = client.get("/api/v1/changes?limit=20", headers=H).json()["items"]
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
        await _backdate_archiving(svc, old, days=120)
        return await purge_expired(svc)

    assert asyncio.run(run()) == 1
    assert _gone(client, old) and not _gone(client, fresh) and not _gone(client, live)


async def _backdate_archiving(svc: object, item: str, *, days: int) -> None:
    await svc.cache._require_conn().execute(  # type: ignore[attr-defined]
        "UPDATE item_archived_at SET at = ? WHERE item_id = ?",
        ((datetime.now(UTC) - timedelta(days=days)).isoformat(), item),
    )


def test_editing_an_archived_item_does_not_restart_its_countdown(
    client: TestClient,  # noqa: F811
) -> None:
    svc = client.app.state.service
    item = _archived(client, "Edited while archived")
    asyncio.run(_backdate_archiving(svc, item, days=120))
    r = client.patch(f"/api/v1/items/{item}", json={"title": "Renamed in the archive"}, headers=H)
    assert r.status_code == 200
    assert asyncio.run(purge_expired(svc)) == 1 and _gone(client, item)


def test_archived_at_is_set_on_archiving_kept_while_archived_and_cleared_on_restore(
    client: TestClient,  # noqa: F811
) -> None:
    item = _archived(client, "Dated")

    def archived_at() -> str | None:
        rows = client.get(
            "/api/v1/queries/search?compact=true&remote=off&q=is:archived%20Dated", headers=H
        ).json()["items"]
        return rows[0]["archived_at"] if rows else None

    first = archived_at()
    assert first is not None
    client.patch(f"/api/v1/items/{item}", json={"title": "Dated again"}, headers=H)
    assert archived_at() == first  # an edit keeps the archiving date
    got = client.get(f"/api/v1/items/{item}", headers=H).json()["item"]
    assert got["archived_at"] == first
    client.patch(f"/api/v1/items/{item}", json={"archived": False}, headers=H)
    restored = client.get(f"/api/v1/items/{item}", headers=H).json()["item"]
    assert restored.get("archived_at") is None


def test_retention_of_zero_days_keeps_everything(client: TestClient) -> None:  # noqa: F811
    svc = client.app.state.service
    item = _archived(client)
    object.__setattr__(svc.settings, "archive_retention_days", 0)
    assert asyncio.run(purge_expired(svc, now=datetime.now(UTC) + timedelta(days=999))) == 0
    assert not _gone(client, item)


def test_one_file_that_cannot_be_removed_does_not_stop_the_others(
    client: TestClient,  # noqa: F811
    tmp_path,  # type: ignore[no-untyped-def]
    monkeypatch,  # type: ignore[no-untyped-def]
    caplog,  # type: ignore[no-untyped-def]
) -> None:
    import base64
    from pathlib import Path

    files = tmp_path / "files"
    client.app.state.service.settings.attachments_path = files
    item = client.post("/api/v1/items", json={"title": "Two files"}, headers=H).json()["id"]
    for name in ("a.txt", "b.txt"):
        body = {"file_name": name, "content_base64": base64.b64encode(name.encode()).decode()}
        assert (
            client.post(f"/api/v1/items/{item}/attachments", json=body, headers=H).status_code < 300
        )
    stored = sorted(files.iterdir())
    assert len(stored) == 2
    locked = stored[0]
    real_unlink = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self == locked:
            raise PermissionError("in use")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=H)
    r = _purge(client, [item])
    assert r.status_code == 200 and r.json()["deleted"] == [item]
    assert sorted(files.iterdir()) == [locked]
    assert "attachment_unlink_failed" in caplog.text


def test_the_count_the_empty_confirm_asks_for_is_what_empty_deletes(
    client: TestClient,  # noqa: F811
) -> None:
    for n in range(3):
        _archived(client, f"Counted {n}")
    answer = client.get(
        "/api/v1/queries/find-items?archived_only=true&source=local"
        "&compact=true&with_total=true&limit=1",
        headers=H,
    )
    assert answer.status_code == 200, answer.text
    total = answer.json()["total"]
    emptied = client.post(
        "/api/v1/archive/purge", json={"all": True, "confirm": "EMPTY ARCHIVE"}, headers=H
    ).json()
    assert total == len(emptied["deleted"]) == 3
