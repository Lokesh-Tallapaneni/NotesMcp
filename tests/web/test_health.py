from veloce import TestClient

from tests.web.conftest import aggregator_app


def test_request_id_header() -> None:
    _, client = aggregator_app()
    r = client.get("/health")
    assert "x-request-id" in r.headers


def test_not_found_error_maps_to_404() -> None:
    _, client = aggregator_app()
    r = client.get("/api/v1/items/01ZZZZZZZZZZZZZZZZZZZZZZZZ")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


def test_health_names_the_server_with_a_stable_instance_id(client: TestClient) -> None:
    first = client.get("/health").json()
    assert first["status"] == "ok" and len(first["instance_id"]) == 32
    assert client.get("/health").json()["instance_id"] == first["instance_id"]
    assert client.get("/api/v1/health").json()["instance_id"] == first["instance_id"]
