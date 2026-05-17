from fastapi.testclient import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


def _client() -> tuple[TestClient, ItemService]:
    svc = ItemService(adapter=FakeAdapter())
    return TestClient(create_app(service=svc)), svc


def test_quick_capture() -> None:
    c, _ = _client()
    r = c.post("/api/items", json={"title": "hello"})
    assert r.status_code == 200
    assert r.json()["title"] == "hello"


def test_mark_done() -> None:
    c, svc = _client()
    task = svc.add_item(title="t", is_task=True)
    r = c.post(f"/api/items/{task.id}/done")
    assert r.status_code == 200
    assert r.json()["done"] is True


def test_set_body() -> None:
    c, svc = _client()
    item = svc.add_item(title="t")
    r = c.patch(f"/api/items/{item.id}/body", json={"body": "new body"})
    assert r.status_code == 200
    assert r.json()["body"] == "new body"


def test_archive() -> None:
    c, svc = _client()
    item = svc.add_item(title="t")
    r = c.post(f"/api/items/{item.id}/archive")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_snooze() -> None:
    c, svc = _client()
    task = svc.add_item(title="t", is_task=True)
    r = c.post(
        f"/api/items/{task.id}/snooze",
        json={"until": "2099-01-01T00:00:00+00:00"},
    )
    assert r.status_code == 200
