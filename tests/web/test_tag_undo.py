"""A tag delete, merge or rename answers its change; reverting that change puts it back."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import tag_id

H = {"X-Requested-With": "NotesMCP"}


def _item(client: TestClient, title: str, tags: list[str]) -> str:
    made = client.post("/api/v1/items", json={"title": title, "tags": tags}, headers=H)
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


def _tags(client: TestClient, item_id: str) -> set[str]:
    return set(client.get(f"/api/v1/items/{item_id}", headers=H).json()["tag_names"])


def _revert(client: TestClient, change_id: int) -> int:
    return client.post(f"/api/v1/changes/{change_id}/revert", headers=H).status_code


def test_a_deleted_tag_comes_back_with_its_id_on_every_item_it_was_on(client: TestClient) -> None:
    first, second = _item(client, "one", ["perf"]), _item(client, "two", ["perf", "ops"])
    perf = tag_id(client, "perf")
    deleted = client.delete(f"/api/v1/tags/{perf}", headers=H)
    assert deleted.status_code == 200, deleted.text
    assert _tags(client, first) == set() and _tags(client, second) == {"ops"}
    assert _revert(client, deleted.json()["change_id"]) == 200
    assert _tags(client, first) == {"perf"} and _tags(client, second) == {"perf", "ops"}
    assert tag_id(client, "perf") == perf


def test_undoing_a_merge_takes_the_target_off_only_the_items_that_gained_it(
    client: TestClient,
) -> None:
    only_old = _item(client, "only old", ["bug"])
    both = _item(client, "both", ["bug", "defect"])
    only_new = _item(client, "only new", ["defect"])
    bug, defect = tag_id(client, "bug"), tag_id(client, "defect")
    merged = client.patch(f"/api/v1/tags/{bug}", json={"name": "defect"}, headers=H)
    assert merged.status_code == 200, merged.text
    assert merged.json()["name"] == "defect" and merged.json()["id"] == defect
    assert _tags(client, only_old) == {"defect"}
    assert _revert(client, merged.json()["change_id"]) == 200
    assert _tags(client, only_old) == {"bug"}
    assert _tags(client, both) == {"bug", "defect"}
    assert _tags(client, only_new) == {"defect"}
    assert tag_id(client, "bug") == bug


def test_a_renamed_tag_is_renamed_back(client: TestClient) -> None:
    item = _item(client, "x", ["prf"])
    prf = tag_id(client, "prf")
    client.patch(f"/api/v1/tags/{prf}", json={"name": "perf"}, headers=H)
    change = client.get("/api/v1/changes", headers=H).json()["items"][0]
    assert change["op"] == "rename_tag"
    assert _revert(client, change["id"]) == 200
    assert _tags(client, item) == {"prf"}


def test_a_deleted_tag_whose_name_is_taken_again_is_not_put_back(client: TestClient) -> None:
    item = _item(client, "x", ["perf"])
    deleted = client.delete(f"/api/v1/tags/{tag_id(client, 'perf')}", headers=H)
    client.post("/api/v1/tags", json={"name": "perf"}, headers=H)
    assert _revert(client, deleted.json()["change_id"]) == 409
    assert _tags(client, item) == set()


def test_a_tag_change_is_undone_once(client: TestClient) -> None:
    _item(client, "x", ["perf"])
    deleted = client.delete(f"/api/v1/tags/{tag_id(client, 'perf')}", headers=H)
    assert _revert(client, deleted.json()["change_id"]) == 200
    assert _revert(client, deleted.json()["change_id"]) == 409
