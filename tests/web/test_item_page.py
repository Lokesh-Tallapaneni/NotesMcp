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
