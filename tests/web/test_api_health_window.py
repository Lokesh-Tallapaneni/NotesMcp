"""The keyed health answer tells clients how long a create's idempotency key is remembered."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def test_health_reports_the_idempotency_window(client: TestClient) -> None:  # noqa: F811
    body = client.get("/api/v1/health", headers=H).json()
    assert body["idempotency_ttl_days"] == client.app.state.service.settings.idempotency_ttl_days


def test_the_rest_of_the_health_answer_is_unchanged(client: TestClient) -> None:  # noqa: F811
    body = client.get("/api/v1/health", headers=H).json()
    assert {"status", "database", "sources", "not_configured"} <= set(body)
    assert body["status"] in {"ready", "ok", "degraded"}
