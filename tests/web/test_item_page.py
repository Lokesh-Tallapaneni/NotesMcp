from fastapi.testclient import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


async def test_item_page_renders_body() -> None:
    svc = ItemService(adapter=FakeAdapter())
    item = await svc.add_item(title="title", body="# heading\n\ncontent")
    client = TestClient(create_app(service=svc))
    r = client.get(f"/item/{item.id}")
    assert r.status_code == 200
    assert "<h1>heading</h1>" in r.text
    assert "title" in r.text
