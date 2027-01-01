import asyncio

import pytest
from veloce import TestClient

from tests.web.conftest import aggregator_app, client  # noqa: F401


def test_item_page_is_a_shell_and_the_view_api_renders_the_body() -> None:
    svc, c = aggregator_app()
    item = asyncio.run(svc.add_item(title="title", body="# heading\n\ncontent"))
    page = c.get(f"/item/{item.id}")
    assert page.status_code == 200
    assert "/static/item.js?v=" in page.text and "secret-body-text" not in page.text
    view = c.get(f"/api/ui/items/{item.id}/view").json()
    assert '<h2 id="h-heading">heading</h2>' in view["rendered_body"]
    assert view["item"]["title"] == "title"


def test_view_api_exposes_the_raw_markdown_for_editing() -> None:
    svc, c = aggregator_app()
    raw = "## Heading\n\n- [ ] task\n- item"
    item = asyncio.run(svc.add_item(title="t", body=raw))
    assert c.get(f"/api/ui/items/{item.id}/view").json()["item"]["body"] == raw


def test_rendered_checkboxes_carry_their_source_line() -> None:
    svc, c = aggregator_app()
    item = asyncio.run(svc.add_item(title="t", body="- [ ] one\n- [x] two"))
    html = c.get(f"/api/ui/items/{item.id}/view").json()["rendered_body"]
    assert 'data-task-line="0"' in html and 'data-task-line="1"' in html


def test_a_missing_item_gets_a_readable_404_page_on_this_machine() -> None:
    _, c = aggregator_app()
    page = c.get("/item/01NOSUCHITEM000000000000")
    assert page.status_code == 404
    assert "This item no longer exists" in page.text and 'href="/tasks"' in page.text
    assert c.get("/api/ui/items/01NOSUCHITEM000000000000/view").status_code == 404


GONE = "/item/01NOSUCHITEM000000000000"


def test_the_gone_page_highlights_nothing_and_offers_a_search() -> None:
    _, c = aggregator_app()
    page = c.get(GONE).text
    # The item may have been a task or a note: no page in the sidebar or phone bar is marked.
    assert 'aria-current="page"' not in page and 'aria-current="true"' not in page
    assert 'action="/search"' in page and 'name="q"' in page
    # One way back, not three: Archive cannot hold the item (archived items still open).
    assert 'href="/archive"' not in page.split("<main", 1)[-1]


@pytest.mark.parametrize(
    ("referer", "href", "label"),
    [
        ("http://testserver/notes?view=all", "/notes?view=all", "Go back"),
        ("http://testserver/projects/01P", "/projects/01P", "Go back"),
        (None, "/today", "Go to Today"),
        ("https://elsewhere.example/notes", "/today", "Go to Today"),
        ("http://testserver//elsewhere.example/x", "/today", "Go to Today"),
        (f"http://testserver{GONE}", "/today", "Go to Today"),
    ],
)
def test_the_gone_page_goes_back_where_you_came_from(
    referer: str | None, href: str, label: str
) -> None:
    _, c = aggregator_app()
    headers = {"Referer": referer} if referer else {}
    page = c.get(GONE, headers=headers).text
    assert f'<a class="btn primary" id="go-back" href="{href}">{label}</a>' in page, page[-900:]


def test_an_existing_item_still_gets_the_item_page() -> None:
    svc, c = aggregator_app()
    item = asyncio.run(svc.add_item(title="here"))
    page = c.get(f"/item/{item.id}")
    assert page.status_code == 200 and "no longer exists" not in page.text


def test_view_shows_waiting_status_and_blocker_titles(client: TestClient) -> None:  # noqa: F811
    blocker = client.post("/api/v1/items", json={"title": "Write the spec", "is_task": True}).json()
    blocked = client.post("/api/v1/items", json={"title": "Ship it", "is_task": True}).json()
    client.post(
        "/api/v1/links",
        json={"from_item_id": blocker["id"], "to_item_id": blocked["id"], "link_type": "blocks"},
    )
    view = client.get(f"/api/ui/items/{blocked['id']}/view").json()
    assert view["status"] == "waiting"
    assert [n["title"] for n in view["relationships"]["waits_on"]] == ["Write the spec"]
    assert client.get(f"/api/ui/items/{blocker['id']}/view").json()["status"] == "open"


def test_toggle_body_task_route_persists_checkbox() -> None:
    svc, c = aggregator_app()
    item = asyncio.run(svc.add_item(title="t", body="- [ ] one\n- [ ] two"))
    r = c.post(
        f"/api/v1/items/{item.id}/body/task",
        json={"line": 1, "checked": True, "expected_updated_at": item.updated_at.isoformat()},
        headers={"X-Requested-With": "NotesMCP"},
    )
    assert r.status_code == 200
    assert r.headers["ETag"] == '"' + r.json()["updated_at"] + '"'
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
    client.post("/api/v1/links", json={"from_item_id": a, "to_item_id": b, "link_type": "blocks"})
    data = client.get("/api/ui/graph").json()
    nodes = {n["title"]: n for n in data["items"]}
    assert nodes["A"]["parent_id"] == epic and nodes["B"]["status"] == "waiting"
    assert [a, b] in data["blocks"]


def test_graph_view_is_empty_for_a_fresh_workspace(client: TestClient) -> None:  # noqa: F811
    assert client.get("/api/ui/graph").json() == {
        "items": [],
        "blocks": [],
        "next_cursor": None,
        "limit": 2000,
        "total": 0,
    }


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
            "/api/v1/links",
            json={"from_item_id": blocker, "to_item_id": target, "link_type": "blocks"},
        )
    waits = client.get(f"/api/ui/items/{target}/view").json()["relationships"]["waits_on"]
    assert {n["title"]: n["status"] for n in waits} == {"Late": "overdue", "Fine": "open"}
    assert client.get(f"/api/ui/items/{done}/view").json()["relationships"]["waits_on"] == []


def test_graph_view_nodes_say_whether_they_are_tasks(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "Do it", "is_task": True})
    client.post("/api/v1/items", json={"title": "Write it", "is_task": False})
    nodes = {n["title"]: n for n in client.get("/api/ui/graph").json()["items"]}
    assert nodes["Do it"]["is_task"] is True and nodes["Write it"]["is_task"] is False


def test_graph_view_nodes_carry_their_project(client: TestClient) -> None:  # noqa: F811
    proj = client.post("/api/v1/projects", json={"name": "P"}).json()["id"]
    inside = client.post(
        "/api/v1/items", json={"title": "In", "is_task": True, "project_id": proj}
    ).json()["id"]
    client.post("/api/v1/items", json={"title": "Out", "is_task": True})
    nodes = {n["title"]: n for n in client.get("/api/ui/graph").json()["items"]}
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
    view = client.get("/api/ui/items/01AZURE00000000000000000A/view").json()
    assert [a["name"] for a in view["remote_attachments"]] == ["flow.png"]
    # Read from the source's record, which stays on the server, as in an export.
    assert "meta" not in view and "AttachedFile" not in json.dumps(view)
    plain = client.post("/api/v1/items", json={"title": "Local"}).json()["id"]
    assert client.get(f"/api/ui/items/{plain}/view").json()["remote_attachments"] == []
    # An agent reading the item is told of them too, as list_item_attachments says.
    read = client.get("/api/v1/items", params={"item_id": "01AZURE00000000000000000A"}).json()
    [file] = view["remote_attachments"]
    assert read["remote_attachments"] == [{k: file[k] for k in ("name", "size", "href")}]
    assert "AttachedFile" not in json.dumps(read)
    assert "remote_attachments" not in client.get(f"/api/v1/items/{plain}").json()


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
    body = client.get(f"/api/ui/items/{item['id']}/view").json()["item"]["body"]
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
    (change,) = client.get(f"/api/v1/changes?item_id={item['id']}").json()["items"]
    assert change["actor"] == "phone" and change["is_agent"] is is_agent


def test_the_item_page_files_history_by_key_kind_not_by_label() -> None:
    from pathlib import Path

    item_js = (
        Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static" / "item.js"
    ).read_text(encoding="utf-8")
    assert "c.is_agent" in item_js and 'c.actor === "local" || c.actor === "web"' not in item_js


def test_ticking_a_checkbox_without_the_version_read_is_refused(
    client: TestClient,  # noqa: F811
) -> None:
    item = client.post("/api/v1/items", json={"title": "list", "body": "- [ ] one"}).json()
    r = _toggle(client, item["id"])
    assert r.status_code == 422 and r.json()["details"]["field"] == "expected_updated_at"
    body = client.get(f"/api/ui/items/{item['id']}/view").json()["item"]["body"]
    assert body == "- [ ] one"


def test_a_stale_if_match_on_a_tick_is_a_412(client: TestClient) -> None:  # noqa: F811
    item = client.post("/api/v1/items", json={"title": "list", "body": "- [ ] one"}).json()
    client.patch(f"/api/v1/items/{item['id']}", json={"body": "- [ ] new\n- [ ] one"})
    r = client.post(
        f"/api/v1/items/{item['id']}/body/task",
        json={"line": 0, "checked": True},
        headers={"X-Requested-With": "NotesMCP", "If-Match": f'"{item["updated_at"]}"'},
    )
    assert r.status_code == 412


def test_a_stale_tick_is_reported_as_stale_even_when_its_line_is_gone(
    client: TestClient,  # noqa: F811
) -> None:
    item = client.post(
        "/api/v1/items", json={"title": "list", "body": "intro\n- [ ] one\n- [ ] two"}
    ).json()
    client.patch(f"/api/v1/items/{item['id']}", json={"body": "- [ ] only"})
    r = client.post(
        f"/api/v1/items/{item['id']}/body/task",
        json={"line": 2, "checked": True, "expected_updated_at": item["updated_at"]},
        headers={"X-Requested-With": "NotesMCP"},
    )
    assert r.status_code == 409 and r.json()["code"] == "stale_write"


def test_an_item_names_its_dependencies_once_and_in_plain_direction(
    client: TestClient,  # noqa: F811
) -> None:
    a = client.post("/api/v1/items", json={"title": "A", "is_task": True}).json()["id"]
    c = client.post("/api/v1/items", json={"title": "C", "is_task": True}).json()["id"]
    client.post("/api/v1/links", json={"from_item_id": a, "to_item_id": c, "link_type": "blocks"})
    first = client.get(f"/api/v1/items/{a}").json()
    second = client.get(f"/api/v1/items/{c}").json()
    for detail in (first, second):
        assert "blockers" not in detail and "blocked_by" not in detail
    assert [n["id"] for n in first["relationships"]["holds_up"]] == [c]
    assert first["relationships"]["waits_on"] == []
    assert [n["id"] for n in second["relationships"]["waits_on"]] == [a]
    assert second["relationships"]["holds_up"] == []
