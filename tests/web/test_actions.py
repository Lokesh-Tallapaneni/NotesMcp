import asyncio

import pytest
from veloce import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


@pytest.fixture
def setup():
    svc = ItemService(adapter=FakeAdapter())
    yield TestClient(create_app(service=svc)), svc


def test_quick_capture(setup) -> None:
    c, _ = setup
    r = c.post("/api/v1/items", json={"title": "hello"})
    assert r.status_code == 200
    assert r.json()["title"] == "hello"


def test_mark_done(setup) -> None:
    c, svc = setup
    task = asyncio.run(svc.add_item(title="t", is_task=True))
    r = c.patch(f"/api/v1/items/{task.id}", json={"done": True})
    assert r.status_code == 200
    assert r.json()["done"] is True


def test_set_body(setup) -> None:
    c, svc = setup
    item = asyncio.run(svc.add_item(title="t"))
    r = c.patch(f"/api/v1/items/{item.id}", json={"body": "new body"})
    assert r.status_code == 200
    assert r.json()["body"] == "new body"


def test_archive(setup) -> None:
    c, svc = setup
    item = asyncio.run(svc.add_item(title="t"))
    r = c.patch(f"/api/v1/items/{item.id}", json={"archived": True})
    assert r.status_code == 200
    assert r.json()["archived"] is True


def test_snooze(setup) -> None:
    c, svc = setup
    task = asyncio.run(svc.add_item(title="t", is_task=True))
    r = c.patch(
        f"/api/v1/items/{task.id}",
        json={"snoozed_until": "2099-01-01T00:00:00+00:00"},
    )
    assert r.status_code == 200
