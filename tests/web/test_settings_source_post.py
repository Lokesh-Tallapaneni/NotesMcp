"""POST /settings/{source} — trial → save → rebuild."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from veloce import TestClient

from notesmcp.aggregator.provider import HealthCheck


@pytest.fixture
def patch_trial(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[bool, str | None], None]:
    """Replace trial_health_check in the routes module so tests skip real providers."""

    def _patch(healthy: bool, exc_class: str | None = None) -> None:
        async def fake(
            name: str, creds: dict[str, str | None], *, cache: object, settings: object
        ) -> HealthCheck:
            return HealthCheck(healthy=healthy, latency_ms=12, exc_class=exc_class)

        # Patch at the exact module where the handler bound the name — the
        # ``sources`` submodule imported it from ``notesmcp.credentials.trial``,
        # so replacing it on the package facade would not affect the bound
        # reference inside the handler.
        monkeypatch.setattr(
            "notesmcp.services.api_keys.trial_health_check",
            fake,
            raising=True,
        )

    return _patch


def test_post_requires_session(client: TestClient) -> None:
    r = client.post("/settings/local", data={}, follow_redirects=False)
    assert r.status_code == 303
    assert "/settings/login" in r.headers["location"]


def test_post_unknown_source_404(authed_client_unlocked: TestClient) -> None:
    r = authed_client_unlocked.post("/settings/nope", data={}, follow_redirects=False)
    assert r.status_code == 404
    assert "Unknown source" in r.text


def test_post_locked_store_400(authed_client: TestClient) -> None:
    """Store is locked (master_key=None at construction) → 400 before trial runs."""
    r = authed_client.post("/settings/local", data={}, follow_redirects=False)
    assert r.status_code == 400
    assert "locked" in r.text.lower()


def test_post_trial_unhealthy_does_not_persist(
    authed_client_unlocked: TestClient,
    patch_trial: Callable[[bool, str | None], None],
) -> None:
    patch_trial(False, "AuthFailed")
    r = authed_client_unlocked.post("/settings/local", data={}, follow_redirects=False)
    assert r.status_code == 400
    assert "AuthFailed" in r.text


def test_post_trial_raises_returns_error(
    authed_client_unlocked: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def boom(
        name: str, creds: dict[str, str | None], *, cache: object, settings: object
    ) -> HealthCheck:
        raise RuntimeError("network down")

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", boom, raising=True)
    r = authed_client_unlocked.post("/settings/local", data={}, follow_redirects=False)
    assert r.status_code == 400
    assert "could not be checked (RuntimeError)" in r.text
    assert "network down" not in r.text


def test_post_trial_green_persists_and_rebuilds(
    authed_client_unlocked: TestClient,
    patch_trial: Callable[[bool, str | None], None],
) -> None:
    patch_trial(True, None)
    r = authed_client_unlocked.post("/settings/local", data={}, follow_redirects=False)
    assert r.status_code == 200
    assert "Saved" in r.text
