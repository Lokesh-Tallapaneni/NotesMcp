"""GET /api/v1/sources/sync-rules reports how background sync is configured."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401


def test_sync_rules_report_the_configured_interval(client: TestClient) -> None:  # noqa: F811
    settings = client.app.state.service.settings
    data = client.get("/api/v1/sources/sync-rules", headers={"X-Requested-With": "NotesMCP"}).json()
    assert data["interval_secs"] == settings.background_sync_interval_secs
    assert data["env_var"] == "NOTESMCP_BACKGROUND_SYNC_INTERVAL_SECS"
    assert isinstance(data["background_sync"], bool)


def test_sync_rules_are_read_only(client: TestClient) -> None:  # noqa: F811
    r = client.post(
        "/api/v1/sources/sync-rules",
        json={"interval_secs": 5},
        headers={"X-Requested-With": "NotesMCP"},
    )
    assert r.status_code in {404, 405}
