"""Saving source credentials never shows the caller what the provider's exception said."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.aggregator.provider import HealthCheck
from notesmcp.web.app import create_app
from tests.web.conftest import _TEST_PASSPHRASE, _attach_csrf
from tests.web.test_settings_source_credentials import _ENV_VARS, _GITHUB, _service

_LEAK = "ghp_LEAKED_TOKEN https://api.example.test/hook?key=abc123"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)

    async def provider_blows_up(
        name: str, creds: dict, *, cache: object, settings: object
    ) -> HealthCheck:
        raise RuntimeError(f"connection failed for {_LEAK}")

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", provider_blows_up)
    c = TestClient(create_app(service=asyncio.run(_service())))
    r = c.post("/settings/login", data={"passphrase": _TEST_PASSPHRASE}, follow_redirects=False)
    assert r.status_code == 303
    _attach_csrf(c, _TEST_PASSPHRASE)
    yield c


def test_the_api_route_does_not_echo_the_providers_exception(client: TestClient) -> None:
    r = client.post("/api/v1/settings/sources/github", json={"values": _GITHUB})
    assert r.status_code == 422
    assert "LEAKED" not in r.text and "abc123" not in r.text
    assert "RuntimeError" in r.text


def test_the_form_route_does_not_echo_the_providers_exception(client: TestClient) -> None:
    r = client.post("/settings/github", data=_GITHUB, follow_redirects=False)
    assert r.status_code == 400
    assert "LEAKED" not in r.text and "abc123" not in r.text
    assert "RuntimeError" in r.text


def test_both_routes_give_the_same_reason(client: TestClient) -> None:
    api = client.post("/api/v1/settings/sources/github", json={"values": _GITHUB}).json()
    form = client.post("/settings/github", data=_GITHUB, follow_redirects=False)
    reason = api["details"]["reason"]
    assert reason in form.text.replace("&#39;", "'")
