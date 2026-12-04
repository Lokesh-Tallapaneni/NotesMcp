import asyncio

import pytest
from veloce import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter
from tests.web.conftest import client  # noqa: F401


def _single_backend() -> tuple[ItemService, TestClient]:
    svc = ItemService(adapter=FakeAdapter())
    return svc, TestClient(create_app(service=svc))


def test_item_page_is_a_shell_and_the_view_api_renders_the_body() -> None:
    svc, c = _single_backend()
    item = asyncio.run(svc.add_item(title="title", body="# heading\n\ncontent"))
    page = c.get(f"/item/{item.id}")
    assert page.status_code == 200
    assert "/static/item.js?v=" in page.text and "secret-body-text" not in page.text
    view = c.get(f"/api/v1/items/{item.id}/view").json()
    assert "<h2>heading</h2>" in view["rendered_body"]
    assert view["item"]["title"] == "title"


def test_view_api_exposes_the_raw_markdown_for_editing() -> None:
    svc, c = _single_backend()
    raw = "## Heading\n\n- [ ] task\n- item"
    item = asyncio.run(svc.add_item(title="t", body=raw))
    assert c.get(f"/api/v1/items/{item.id}/view").json()["item"]["body"] == raw


def test_rendered_checkboxes_carry_their_source_line() -> None:
    svc, c = _single_backend()
    item = asyncio.run(svc.add_item(title="t", body="- [ ] one\n- [x] two"))
    html = c.get(f"/api/v1/items/{item.id}/view").json()["rendered_body"]
    assert 'data-task-line="0"' in html and 'data-task-line="1"' in html


def test_a_missing_item_gets_a_readable_404_page_on_this_machine() -> None:
    _, c = _single_backend()
    page = c.get("/item/01NOSUCHITEM000000000000")
    assert page.status_code == 404
    assert "This item no longer exists" in page.text and 'href="/tasks"' in page.text
    assert c.get("/api/v1/items/01NOSUCHITEM000000000000/view").status_code == 404


def test_an_existing_item_still_gets_the_item_page() -> None:
    svc, c = _single_backend()
    item = asyncio.run(svc.add_item(title="here"))
    page = c.get(f"/item/{item.id}")
    assert page.status_code == 200 and "no longer exists" not in page.text


def test_view_shows_waiting_status_and_blocker_titles(client: TestClient) -> None:  # noqa: F811
    blocker = client.post("/api/v1/items", json={"title": "Write the spec", "is_task": True}).json()
    blocked = client.post("/api/v1/items", json={"title": "Ship it", "is_task": True}).json()
    client.post(
        "/api/v1/dependencies/manage",
        json={"action": "add", "blocker_id": blocker["id"], "blocked_id": blocked["id"]},
    )
    view = client.get(f"/api/v1/items/{blocked['id']}/view").json()
    assert view["status"] == "waiting"
    assert [n["title"] for n in view["relationships"]["waits_on"]] == ["Write the spec"]
    assert client.get(f"/api/v1/items/{blocker['id']}/view").json()["status"] == "open"


def test_toggle_body_task_route_persists_checkbox() -> None:
    svc, c = _single_backend()
    item = asyncio.run(svc.add_item(title="t", body="- [ ] one\n- [ ] two"))
    r = c.post(
        f"/api/v1/items/{item.id}/body/task",
        json={"line": 1, "checked": True},
        headers={"X-Requested-With": "NotesMCP"},
    )
    assert r.status_code == 200
    assert asyncio.run(svc.get_item(item.id)).item.body == "- [ ] one\n- [x] two"


@pytest.mark.parametrize("path", ["/tree", "/map"])
def test_tree_and_map_pages_render_the_shell(client: TestClient, path: str) -> None:  # noqa: F811
    r = client.get(path)
    assert r.status_code == 200 and "/static/graph.js?v=" in r.text


def test_graph_view_reports_parents_dependencies_and_status(client: TestClient) -> None:  # noqa: F811
    epic = client.post("/api/v1/items", json={"title": "Epic", "is_task": True}).json()["id"]
    a = client.post("/api/v1/items", json={"title": "A", "is_task": True}).json()["id"]
    b = client.post("/api/v1/items", json={"title": "B", "is_task": True}).json()["id"]
    client.patch(f"/api/v1/items/{a}", json={"parent_id": epic})
    client.post(
        "/api/v1/dependencies/manage", json={"action": "add", "blocker_id": a, "blocked_id": b}
    )
    data = client.get("/api/v1/graph").json()
    nodes = {n["title"]: n for n in data["nodes"]}
    assert nodes["A"]["parent_id"] == epic and nodes["B"]["status"] == "waiting"
    assert [a, b] in data["blocks"]


def test_graph_view_is_empty_for_a_fresh_workspace(client: TestClient) -> None:  # noqa: F811
    assert client.get("/api/v1/graph").json() == {"nodes": [], "blocks": []}


def test_relationship_nodes_carry_a_status_for_the_status_shapes(client: TestClient) -> None:  # noqa: F811
    from datetime import UTC, datetime, timedelta

    late = client.post("/api/v1/items", json={"title": "Late", "is_task": True}).json()["id"]
    client.patch(
        f"/api/v1/items/{late}", json={"due": (datetime.now(UTC) - timedelta(days=2)).isoformat()}
    )
    ok = client.post("/api/v1/items", json={"title": "Fine", "is_task": True}).json()["id"]
    done = client.post("/api/v1/items", json={"title": "Done", "is_task": True}).json()["id"]
    client.patch(f"/api/v1/items/{done}", json={"done": True})
    target = client.post("/api/v1/items", json={"title": "Target", "is_task": True}).json()["id"]
    for blocker in (late, ok):
        client.post(
            "/api/v1/dependencies/manage",
            json={"action": "add", "blocker_id": blocker, "blocked_id": target},
        )
    waits = client.get(f"/api/v1/items/{target}/view").json()["relationships"]["waits_on"]
    assert {n["title"]: n["status"] for n in waits} == {"Late": "overdue", "Fine": "open"}
    assert client.get(f"/api/v1/items/{done}/view").json()["relationships"]["waits_on"] == []


def test_graph_view_nodes_say_whether_they_are_tasks(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "Do it", "is_task": True})
    client.post("/api/v1/items", json={"title": "Write it", "is_task": False})
    nodes = {n["title"]: n for n in client.get("/api/v1/graph").json()["nodes"]}
    assert nodes["Do it"]["is_task"] is True and nodes["Write it"]["is_task"] is False


def test_graph_view_nodes_carry_their_project(client: TestClient) -> None:  # noqa: F811
    proj = client.post("/api/v1/projects/manage", json={"action": "create", "name": "P"}).json()[
        "id"
    ]
    inside = client.post(
        "/api/v1/items", json={"title": "In", "is_task": True, "project_id": proj}
    ).json()["id"]
    client.post("/api/v1/items", json={"title": "Out", "is_task": True})
    nodes = {n["title"]: n for n in client.get("/api/v1/graph").json()["nodes"]}
    assert nodes["In"]["project_id"] == proj and nodes["In"]["id"] == inside
    assert nodes["Out"]["project_id"] is None


def test_item_view_lists_remote_attachments_from_the_stored_payload(client: TestClient) -> None:  # noqa: F811
    import asyncio
    import json

    guid = "0b8c3d52-6f1e-4a47-9f0a-2b7c1d9e8f10"
    cache = client.app.state.service.cache
    asyncio.run(
        cache.upsert_item(
            id="01AZURE00000000000000000A",
            source="azure",
            external_id="1117",
            title="Wallets",
            is_task=True,
            raw_payload=json.dumps(
                {
                    "relations": [
                        {
                            "rel": "AttachedFile",
                            "url": f"https://dev.azure.com/o/p/_apis/wit/attachments/{guid}",
                            "attributes": {"name": "flow.png", "resourceSize": 10},
                        }
                    ]
                }
            ),
        )
    )
    view = client.get("/api/v1/items/01AZURE00000000000000000A/view").json()
    assert [a["name"] for a in view["remote_attachments"]] == ["flow.png"]
    plain = client.post("/api/v1/items", json={"title": "Local"}).json()["id"]
    assert client.get(f"/api/v1/items/{plain}/view").json()["remote_attachments"] == []


def _toggle(client: TestClient, item_id: str, **extra: object) -> object:  # noqa: F811
    return client.post(
        f"/api/v1/items/{item_id}/body/task",
        json={"line": 0, "checked": True, **extra},
        headers={"X-Requested-With": "NotesMCP"},
    )


def test_ticking_a_checkbox_after_someone_else_edited_the_note_is_refused(
    client: TestClient,  # noqa: F811
) -> None:
    item = client.post("/api/v1/items", json={"title": "list", "body": "- [ ] one"}).json()
    client.patch(f"/api/v1/items/{item['id']}", json={"body": "- [ ] new first\n- [ ] one"})
    r = _toggle(client, item["id"], expected_updated_at=item["updated_at"])
    assert r.status_code == 409
    body = client.get(f"/api/v1/items/{item['id']}/view").json()["item"]["body"]
    assert body == "- [ ] new first\n- [ ] one"


def test_ticking_a_checkbox_on_the_version_read_applies(client: TestClient) -> None:  # noqa: F811
    item = client.post("/api/v1/items", json={"title": "list", "body": "- [ ] one"}).json()
    r = _toggle(client, item["id"], expected_updated_at=item["updated_at"])
    assert r.status_code == 200 and r.json()["body"] == "- [x] one"


@pytest.mark.parametrize(("kind", "is_agent"), [("person", False), ("agent", True)])
def test_item_history_says_whether_a_person_or_an_agent_made_each_change(
    client: TestClient,  # noqa: F811
    kind: str,
    is_agent: bool,
) -> None:
    from notesmcp.security import api_keys as ak

    key = asyncio.run(
        ak.mint(client.app.state.service.cache, label="phone", scope="write", kind=kind)
    )
    item = client.post(
        "/api/v1/items",
        json={"title": "t"},
        headers={"Authorization": f"Bearer {key.token}", "X-Requested-With": "NotesMCP"},
    ).json()
    (change,) = client.get(f"/api/v1/items/{item['id']}/history").json()["changes"]
    assert change["actor"] == "phone" and change["is_agent"] is is_agent


def test_the_item_page_files_history_by_key_kind_not_by_label() -> None:
    from pathlib import Path

    item_js = (
        Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static" / "item.js"
    ).read_text(encoding="utf-8")
    assert "c.is_agent" in item_js and 'c.actor === "local" || c.actor === "web"' not in item_js
