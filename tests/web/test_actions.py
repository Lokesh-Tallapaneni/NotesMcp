import pytest_asyncio
from fastapi.testclient import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


@pytest_asyncio.fixture
async def setup():
    svc = ItemService(adapter=FakeAdapter())
    yield TestClient(create_app(service=svc)), svc


def test_quick_capture(setup) -> None:
    c, _ = setup
    r = c.post("/api/items", json={"title": "hello"})
    assert r.status_code == 200
    assert r.json()["title"] == "hello"


async def test_mark_done(setup) -> None:
    c, svc = setup
    task = await svc.add_item(title="t", is_task=True)
    r = c.post(f"/api/items/{task.id}/done")
    assert r.status_code == 200
    assert r.json()["done"] is True


async def test_set_body(setup) -> None:
    c, svc = setup
    item = await svc.add_item(title="t")
    r = c.patch(f"/api/items/{item.id}/body", json={"body": "new body"})
    assert r.status_code == 200
    assert r.json()["body"] == "new body"


async def test_archive(setup) -> None:
    c, svc = setup
    item = await svc.add_item(title="t")
    r = c.post(f"/api/items/{item.id}/archive")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


async def test_snooze(setup) -> None:
    c, svc = setup
    task = await svc.add_item(title="t", is_task=True)
    r = c.post(
        f"/api/items/{task.id}/snooze",
        json={"until": "2099-01-01T00:00:00+00:00"},
    )
    assert r.status_code == 200
