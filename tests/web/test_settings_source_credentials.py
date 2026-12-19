"""Saving, clearing and disconnecting source credentials through the settings API."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.contract import HealthCheck
from notesmcp.web.app import create_app
from tests.databases import make_cache
from tests.web.conftest import _TEST_PASSPHRASE, _attach_csrf

_GITHUB = {"token": "ghp_x", "login": "me", "owners": "me", "webhook_secret": "s3cret"}
_XRW = {"X-Requested-With": "NotesMCP"}
_ENV_VARS = (
    "NOTESMCP_GITHUB_TOKEN",
    "NOTESMCP_GITHUB_LOGIN",
    "NOTESMCP_GITHUB_OWNERS",
    "NOTESMCP_GITHUB_WEBHOOK_SECRET",
)


async def _service() -> AggregatorService:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=_TEST_PASSPHRASE)
    sources = await build_sources(
        names=["local", "github"], cache=cache, settings=settings, credential_store=store
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)

    async def healthy(name: str, creds: dict, *, cache: object, settings: object) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", healthy)
    svc = asyncio.run(_service())
    c = TestClient(create_app(service=svc))
    r = c.post("/settings/login", data={"passphrase": _TEST_PASSPHRASE}, follow_redirects=False)
    assert r.status_code == 303
    _attach_csrf(c, _TEST_PASSPHRASE)
    yield c


def _svc(client: TestClient) -> AggregatorService:
    svc: AggregatorService = client.app.state.service
    return svc


def _stored(client: TestClient) -> dict[str, str]:
    return asyncio.run(_svc(client).credential_store.list_for("github"))


def _connect(client: TestClient) -> None:
    r = client.put("/api/v1/sources/github/credentials", json={"values": _GITHUB})
    assert r.status_code == 200, r.text


def test_an_optional_field_can_be_cleared(client: TestClient) -> None:
    _connect(client)
    r = client.put(
        "/api/v1/sources/github/credentials", json={"values": {}, "clear": ["webhook_secret"]}
    )
    assert r.status_code == 200 and r.json()["cleared"] == ["webhook_secret"]
    assert "webhook_secret" not in _stored(client)
    assert _stored(client)["token"] == "ghp_x"


def test_a_blank_field_without_clear_keeps_the_stored_value(client: TestClient) -> None:
    _connect(client)
    r = client.put("/api/v1/sources/github/credentials", json={"values": {"webhook_secret": ""}})
    assert r.status_code == 200 and r.json()["cleared"] == []
    assert _stored(client)["webhook_secret"] == "s3cret"


@pytest.mark.parametrize(
    ("values", "clear", "reason"),
    [
        # Named as a save names a field: the source's title, else the field's label.
        ({}, ["token"], "Personal Access Token is required and cannot be cleared"),
        ({}, ["nope"], "GitHub has no field 'nope'"),
        ({"webhook_secret": "new"}, ["webhook_secret"], "Webhook secret has a value and is also"),
    ],
)
def test_clearing_is_refused_for_bad_fields_and_nothing_changes(
    client: TestClient, values: dict, clear: list[str], reason: str
) -> None:
    _connect(client)
    r = client.put("/api/v1/sources/github/credentials", json={"values": values, "clear": clear})
    assert r.status_code == 422 and reason in r.text
    assert _stored(client) == _GITHUB


def test_saving_warns_which_fields_an_environment_variable_overrides(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_GITHUB_LOGIN", "someone-else")
    r = client.put("/api/v1/sources/github/credentials", json={"values": _GITHUB})
    assert r.status_code == 200
    assert r.json()["env_overrides"] == [{"field": "login", "env_var": "NOTESMCP_GITHUB_LOGIN"}]


def test_saving_without_environment_variables_reports_no_override(client: TestClient) -> None:
    r = client.put("/api/v1/sources/github/credentials", json={"values": _GITHUB})
    assert r.json()["env_overrides"] == []


def _add_github_item(client: TestClient) -> None:
    asyncio.run(
        _svc(client).cache.upsert_item(id="g1", source="github", external_id="me/r#1", title="t")
    )


def test_disconnect_removes_credentials_and_keeps_items_by_default(client: TestClient) -> None:
    _connect(client)
    _add_github_item(client)
    assert _svc(client).is_configured("github")

    r = client.delete("/api/v1/sources/github/credentials", headers=_XRW)

    assert r.status_code == 200
    body = r.json()
    assert body["removed_fields"] == sorted(_GITHUB)
    assert (body["items_purged"], body["items_kept"], body["configured"]) == (0, 1, False)
    assert _stored(client) == {}
    assert not _svc(client).is_configured("github")
    assert asyncio.run(_svc(client).cache.count_items(source="github")) == 1


def test_disconnect_can_purge_the_cached_items(client: TestClient) -> None:
    _connect(client)
    _add_github_item(client)
    r = client.delete("/api/v1/sources/github/credentials?purge_items=true", headers=_XRW)
    assert (r.json()["items_purged"], r.json()["items_kept"]) == (1, 0)
    assert asyncio.run(_svc(client).cache.count_items(source="github")) == 0


def test_disconnect_reports_a_source_still_configured_from_the_environment(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _connect(client)
    for var, value in zip(_ENV_VARS[:3], ("t", "me", "me"), strict=True):
        monkeypatch.setenv(var, value)
    body = client.delete("/api/v1/sources/github/credentials", headers=_XRW).json()
    assert body["configured"] is True
    assert [o["field"] for o in body["env_overrides"]] == ["token", "login", "owners"]


def test_disconnect_refuses_an_unknown_source(client: TestClient) -> None:
    r = client.delete("/api/v1/sources/nope/credentials", headers=_XRW)
    assert r.status_code == 404 and r.json()["code"] == "unknown_source"


def test_saving_refuses_an_unknown_source(client: TestClient) -> None:
    r = client.put("/api/v1/sources/nope/credentials", json={"values": {}}, headers=_XRW)
    assert r.status_code == 404 and r.json()["code"] == "unknown_source"


def test_disconnect_needs_an_admin_key(client: TestClient) -> None:
    from notesmcp.security import api_keys as ak

    _connect(client)
    minted = asyncio.run(ak.mint(_svc(client).cache, label="w", scope="write", kind="person"))
    r = client.delete(
        "/api/v1/sources/github/credentials",
        headers={"Authorization": f"Bearer {minted.token}"},
    )
    assert r.status_code == 403
    assert _stored(client) == _GITHUB


def test_disconnect_needs_more_than_a_read_key(client: TestClient) -> None:
    from notesmcp.security import api_keys as ak

    _connect(client)
    minted = asyncio.run(ak.mint(_svc(client).cache, label="r", scope="read", kind="person"))
    r = client.delete(
        "/api/v1/sources/github/credentials",
        headers={"Authorization": f"Bearer {minted.token}"},
    )
    assert r.status_code == 403
    assert _stored(client) == _GITHUB


def test_disconnect_purge_is_a_query_parameter_not_a_body_field(client: TestClient) -> None:
    _connect(client)
    _add_github_item(client)
    r = client.request(
        "DELETE", "/api/v1/sources/github/credentials", json={"purge_items": True}, headers=_XRW
    )
    assert r.status_code == 200
    assert (r.json()["items_purged"], r.json()["items_kept"]) == (0, 1)


def test_the_old_disconnect_route_is_gone(client: TestClient) -> None:
    r = client.post("/api/v1/settings/sources/github/disconnect", json={})
    assert r.status_code in (404, 405)


def test_saving_returns_the_providers_connect_warnings(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def warns(name: str, creds: dict, *, cache: object, settings: object) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None, warnings=("no Due column",))

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", warns)
    r = client.put("/api/v1/sources/github/credentials", json={"values": _GITHUB})
    assert r.json()["warnings"] == ["no Due column"]


def test_a_source_status_warning_reaches_the_cards_and_status(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:

    _connect(client)
    source = _svc(client).get_source("github")
    assert source is not None
    monkeypatch.setattr(source, "status_warnings", lambda: ("pruning skipped",))
    cards = client.get("/api/v1/sources").json()["items"]
    assert next(c for c in cards if c["name"] == "github")["warnings"] == ["pruning skipped"]
    status = client.get("/api/v1/sources/github").json()
    assert status["warnings"] == ["pruning skipped"]


def test_without_warnings_the_lists_are_empty(client: TestClient) -> None:
    r = client.put("/api/v1/sources/github/credentials", json={"values": _GITHUB})
    assert r.json()["warnings"] == []
    cards = client.get("/api/v1/sources").json()["items"]
    assert all(c["warnings"] == [] for c in cards)


def test_a_missing_required_field_is_named_before_the_provider_is_asked(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    async def record(name: str, creds: dict, *, cache: object, settings: object) -> HealthCheck:
        asked.append(name)
        return HealthCheck(healthy=False, latency_ms=1, exc_class="AuthError")

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", record)
    r = client.put(
        "/api/v1/sources/github/credentials", json={"values": {"token": "ghp_x", "owners": "me"}}
    )
    assert r.status_code == 422, r.text
    assert "GitHub username is required" in r.json()["message"]
    assert asked == [] and _stored(client) == {}


def test_an_unknown_field_is_refused_and_nothing_is_stored(client: TestClient) -> None:
    r = client.put("/api/v1/sources/github/credentials", json={"values": {**_GITHUB, "nope": "x"}})
    assert r.status_code == 422, r.text
    assert "nope" in r.json()["message"]
    assert _stored(client) == {}


def test_every_route_words_an_unknown_source_the_same_way(client: TestClient) -> None:
    # Sync, read and credentials share one guard, so the message lists the real sources.
    answers = [
        client.post("/api/v1/sources/sync", json={"source": "nope"}, headers=_XRW),
        client.delete("/api/v1/sources/nope/credentials", headers=_XRW),
    ]
    for r in answers:
        assert r.status_code == 404 and r.json()["code"] == "unknown_source", r.text[:200]
        assert "sources are" in r.text, r.text[:200]
