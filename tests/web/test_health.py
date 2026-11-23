from veloce import TestClient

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
    r = client.get("/api/v1/items/01ZZZZZZZZZZZZZZZZZZZZZZZZ")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


def test_health_names_the_server_with_a_stable_instance_id(client: TestClient) -> None:
    first = client.get("/health").json()
    assert first["status"] == "ok" and len(first["instance_id"]) == 32
    assert client.get("/health").json()["instance_id"] == first["instance_id"]
    assert client.get("/api/v1/health").json()["instance_id"] == first["instance_id"]


def test_health_without_the_settings_table_has_no_instance_id() -> None:
    client = TestClient(create_app(service=ItemService(adapter=FakeAdapter())))
    assert "instance_id" not in client.get("/health").json()
