from fastapi.testclient import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


def _client() -> TestClient:
    svc = ItemService(adapter=FakeAdapter())
    return TestClient(create_app(service=svc))


def test_root_redirects_today() -> None:
    c = _client()
    r = c.get("/", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert r.headers["location"].endswith("/today")


def test_today_renders() -> None:
    c = _client()
    r = c.get("/today")
    assert r.status_code == 200
    assert "Today" in r.text


def test_inbox_renders() -> None:
    c = _client()
    r = c.get("/inbox")
    assert r.status_code == 200


def test_search_renders() -> None:
    c = _client()
    r = c.get("/search", params={"q": "anything"})
    assert r.status_code == 200
