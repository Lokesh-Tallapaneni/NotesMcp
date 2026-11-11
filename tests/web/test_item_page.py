import asyncio

from veloce import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


def test_item_page_renders_body() -> None:
    svc = ItemService(adapter=FakeAdapter())
    item = asyncio.run(svc.add_item(title="title", body="# heading\n\ncontent"))
    client = TestClient(create_app(service=svc))
    r = client.get(f"/item/{item.id}")
    assert r.status_code == 200
    assert "<h1>heading</h1>" in r.text
    assert "title" in r.text


def test_item_page_editing_needs_no_eval_and_exposes_raw_markdown() -> None:
    svc = ItemService(adapter=FakeAdapter())
    raw = "## Heading\n\n- [ ] task\n- item"
    item = asyncio.run(svc.add_item(title="t", body=raw))
    r = TestClient(create_app(service=svc)).get(f"/item/{item.id}")
    assert "hx-vals" not in r.text
    assert f'data-save-url="/api/items/{item.id}"' in r.text
    assert f'data-save-url="/api/items/{item.id}/body"' in r.text
    assert 'id="body-raw"' in r.text
    assert raw in r.text


def test_item_page_shows_blocker_titles_not_ids_and_no_empty_metadata() -> None:
    svc = ItemService(adapter=FakeAdapter())
    blocker = asyncio.run(svc.add_item(title="Write the spec", is_task=True))
    blocked = asyncio.run(svc.add_item(title="Ship it", is_task=True))
    asyncio.run(svc.add_dependency(blocker.id, blocked.id))
    client = TestClient(create_app(service=svc))
    page = client.get(f"/item/{blocked.id}").text
    assert ">Write the spec</a>" in page
    assert f">{blocker.id}</a>" not in page
    assert "Priority" not in page
    assert "<span>Source" not in page
    assert "+00:00" not in client.get(f"/item/{blocker.id}").text.split("</header>")[0]


def test_toggle_body_task_route_persists_checkbox() -> None:
    svc = ItemService(adapter=FakeAdapter())
    item = asyncio.run(svc.add_item(title="t", body="- [ ] one\n- [ ] two"))
    client = TestClient(create_app(service=svc))
    r = client.post(
        f"/api/items/{item.id}/body/task",
        json={"line": 1, "checked": True},
        headers={"X-Requested-With": "NotesMCP"},
    )
    assert r.status_code == 200
    assert asyncio.run(svc.get_item(item.id)).item.body == "- [ ] one\n- [x] two"
