from veloce import TestClient

from tests.web.conftest import aggregator_app


def test_request_id_header() -> None:
    _, client = aggregator_app()
    r = client.get("/healthz")
    assert "x-request-id" in r.headers


def test_not_found_error_maps_to_404() -> None:
    _, client = aggregator_app()
    r = client.get("/api/v1/items/01ZZZZZZZZZZZZZZZZZZZZZZZZ")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


def test_health_names_the_server_with_a_stable_instance_id(client: TestClient) -> None:
    first = client.get("/healthz").json()
    assert first["status"] == "ok" and len(first["instance_id"]) == 32
    assert client.get("/healthz").json()["instance_id"] == first["instance_id"]
    assert client.get("/api/v1/health").json()["instance_id"] == first["instance_id"]


def test_the_old_root_health_route_is_gone(client: TestClient) -> None:
    assert client.get("/health").status_code == 404
