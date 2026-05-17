from fastapi.testclient import TestClient

from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app
from tests.core.fake_adapter import FakeAdapter


def test_health() -> None:
    app = create_app(service=ItemService(adapter=FakeAdapter()))
    client = TestClient(app)
    assert client.get("/health").json() == {"status": "ok"}


def test_request_id_header() -> None:
    app = create_app(service=ItemService(adapter=FakeAdapter()))
    client = TestClient(app)
    r = client.get("/health")
    assert "x-request-id" in r.headers


def test_not_found_error_maps_to_404() -> None:
    app = create_app(service=ItemService(adapter=FakeAdapter()))
    client = TestClient(app)
    r = client.get("/api/items/01ZZZZZZZZZZZZZZZZZZZZZZZZ")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"
