"""Rehearsal: a fake provider is added with one package and one registry line, nothing else.

``tests/registry/fake_provider`` is written the way a new provider would be (client, source,
spec). The registry's index is swapped for one built from the built-ins plus ``ACME_SPEC``;
no other code is edited or patched, and the whole app is driven through it: settings and
credentials, bootstrap, the Settings Sources card, saving credentials (trial check), sync,
reads (REST and MCP), the catalog, the capability gate, status cards, the per-source sync route
and its rate limit, and a signed webhook.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import respx
from httpx import Response
from veloce.testclient import AsyncTestClient

from notesmcp import bootstrap
from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.store import CredentialStore
from notesmcp.registry import lookup
from notesmcp.security.session import COOKIE_NAME, CSRF_HEADER, csrf_token
from notesmcp.web.app import create_app
from tests.databases import make_cache
from tests.mcp_server._helpers import make_server, mcp_call
from tests.providers._context import source_context
from tests.registry.fake_provider.client import BASE_URL
from tests.registry.fake_provider.source import SIGNATURE_HEADER, AcmeSource, sign
from tests.registry.fake_provider.spec import ACME_SPEC
from tests.sources._conformance import SourceConformance

_PASSPHRASE = "rehearsal-master-key"
_USER = "me@example.com"
_TASKS = [
    {
        "id": "t-1",
        "title": "Ship the rehearsal",
        "body": "- [ ] first step",
        "assignee": _USER,
        "state": "open",
        "type": "Bug",
    },
    {"id": "t-2", "title": "Someone else's task", "assignee": "them@example.com"},
]


@pytest.fixture(autouse=True)
def _acme_registered() -> Iterator[None]:
    # The one registry line, built through the production validation.
    with lookup.extended(ACME_SPEC):
        yield


@pytest.fixture
def clean_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _PASSPHRASE)
    return tmp_path


def _settings(tmp_path: Path) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None, sources="local,acme", sqlite_path=tmp_path / "notes.db"
    )


@contextmanager
def acme_api(tasks: list[dict[str, Any]] | None = None) -> Iterator[respx.MockRouter]:
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as api:
        api.get("/v1/me", name="me").respond(200, json={"user": _USER})
        api.get("/v1/tasks", name="tasks").respond(200, json={"tasks": tasks or _TASKS})
        api.post(path__regex=r"^/v1/tasks/[^/]+/close$", name="close").respond(204)
        api.post(path__regex=r"^/v1/tasks/[^/]+/reopen$", name="reopen").respond(204)
        yield api


@contextmanager
def failing_acme_api() -> Iterator[respx.MockRouter]:
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as api:
        api.get("/v1/me").respond(200, json={"user": _USER})
        api.get("/v1/tasks").mock(return_value=Response(500, json={}))
        yield api


async def test_settings_and_env_credentials_resolve_from_the_spec(
    clean_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(clean_env)
    assert bootstrap.resolve_source_names(settings) == ["local", "acme"]
    assert settings.stale_secs("acme") == 120
    assert settings.ratelimit_floor("acme") == 5
    view = settings.provider("acme")
    assert (view.name, view.stale_secs, view.ratelimit_floor) == ("acme", 120, 5)
    assert view.request_timeout == settings.github_request_timeout
    assert view.cache_path == settings.github_cache_path.with_name("acme_cache.db")

    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    store = CredentialStore(cache=cache, master_key=None)
    try:
        unset = await build_sources(
            names=["acme"], cache=cache, settings=settings, credential_store=store
        )
        assert isinstance(unset["acme"], UnconfiguredSource)
        monkeypatch.setenv("NOTESMCP_ACME_TOKEN", "tok-env")
        monkeypatch.setenv("NOTESMCP_ACME_USER", _USER)
        built = await build_sources(
            names=["acme"], cache=cache, settings=settings, credential_store=store
        )
        source = built["acme"]
        assert isinstance(source, AcmeSource)
        assert source.identity == _USER
    finally:
        await cache.close()


@pytest.fixture
async def app(clean_env: Path) -> AsyncIterator[tuple[AggregatorService, AsyncTestClient]]:
    svc, _ = await bootstrap.build_service(_settings(clean_env))
    async with AsyncTestClient(create_app(service=svc)) as http:
        login = await http.post(
            "/settings/login", data={"passphrase": _PASSPHRASE}, follow_redirects=False
        )
        assert login.status_code == 303, login.text
        http._base_headers[CSRF_HEADER] = csrf_token(
            http.cookies.get(COOKIE_NAME), master_key=_PASSPHRASE
        )
        http._base_headers["X-Requested-With"] = "NotesMCP"
        yield svc, http
    await svc.close()
    await svc.cache.close()


async def _connect(http: AsyncTestClient) -> None:
    with acme_api() as api:
        saved = await http.post(
            "/api/v1/settings/sources/acme",
            json={"values": {"token": "tok", "user": _USER, "webhook_secret": "hush"}},
        )
        assert saved.status_code == 200, saved.text
        assert api["me"].called, "the trial check talks to the provider"


async def _sync(http: AsyncTestClient) -> Any:
    with acme_api():
        return await http.post("/api/v1/sources/sync", json={"source": "acme"})


async def test_the_sources_card_shows_the_spec_fields_and_saving_connects(
    app: tuple[AggregatorService, AsyncTestClient],
) -> None:
    svc, http = app
    assert not svc.is_configured("acme")
    cards = (await http.get("/api/v1/settings/sources")).json()["items"]
    card = next(c for c in cards if c["name"] == "acme")
    assert card["title"] == "Acme Tasks"
    assert [(f["key"], f["env_var"], f["state"]) for f in card["fields"]] == [
        ("token", "NOTESMCP_ACME_TOKEN", "unset"),
        ("user", "NOTESMCP_ACME_USER", "unset"),
        ("webhook_secret", "NOTESMCP_ACME_WEBHOOK_SECRET", "unset"),
    ]
    with respx.mock(base_url=BASE_URL, assert_all_called=False) as api:
        api.get("/v1/me").respond(401)
        refused = await http.post(
            "/api/v1/settings/sources/acme", json={"values": {"token": "bad", "user": _USER}}
        )
    assert refused.status_code >= 400
    assert not svc.is_configured("acme")

    await _connect(http)
    assert svc.is_configured("acme")
    cards = (await http.get("/api/v1/settings/sources")).json()["items"]
    states = {f["key"]: f["state"] for c in cards if c["name"] == "acme" for f in c["fields"]}
    assert states == {"token": "saved", "user": "saved", "webhook_secret": "saved"}


async def test_a_sync_lands_items_that_every_read_shows(
    app: tuple[AggregatorService, AsyncTestClient],
) -> None:
    svc, http = app
    await _connect(http)
    synced = await _sync(http)
    assert synced.status_code == 200, synced.text
    assert synced.json()["results"]["acme"]["items_upserted"] == 2
    assert synced.headers["x-ratelimit-limit"] == "10"

    rows = await svc.cache.find_item_rows(source="acme", include_archived=True)
    assert sorted(r["external_id"] for r in rows) == ["t-1", "t-2"]
    listed = (await http.get("/api/v1/queries/find-items", params={"source": "acme"})).json()
    assert {i["title"] for i in listed["items"]} == {t["title"] for t in _TASKS}
    assert {i["source"] for i in listed["items"]} == {"acme"}
    mine = await http.get(
        "/api/v1/queries/find-items", params={"source": "acme", "assigned_to_me": "true"}
    )
    assert [i["title"] for i in mine.json()["items"]] == ["Ship the rehearsal"]
    # The assignee filter reads the ItemMeta keys the source wrote.
    theirs = await http.get("/api/ui/tasks/view", params={"assignee": "them@"})
    assert [t["title"] for t in theirs.json()["items"]] == ["Someone else's task"]
    server = await make_server(svc)
    via_mcp = await mcp_call(server, "find_items", source="acme")
    assert len(via_mcp["items"]) == 2

    status = (await http.get("/api/v1/sources/acme")).json()
    assert (status["name"], status["items_total"], status["error"]) == ("acme", 2, None)
    cards = (await http.get("/api/v1/sources")).json()["items"]
    card = next(c for c in cards if c["name"] == "acme")
    assert (card["state"], card["items_total"], card["assigned_to_me"]) == ("ok", 2, 1)
    assert card["identity"] == _USER
    # Clients name and tag the provider from its spec, with no table of their own.
    assert (card["title"], card["short_code"], card["hide_ref"]) == ("Acme Tasks", "AC", True)


def test_the_catalog_lists_the_fake() -> None:
    entry = next(e for e in lookup.catalog() if e.name == "acme")
    assert (entry.title, entry.short_code, entry.hide_ref) == ("Acme Tasks", "AC", True)
    assert entry.capabilities == ("mark_done", "mark_undone", "webhook")


async def test_a_declared_write_runs_and_an_undeclared_one_is_refused_by_title(
    app: tuple[AggregatorService, AsyncTestClient],
) -> None:
    svc, http = app
    await _connect(http)
    await _sync(http)
    row = await svc.cache.get_item_by_external(source="acme", external_id="t-1")
    assert row is not None
    with acme_api() as api:
        done = await http.patch(f"/api/v1/items/{row['id']}", json={"done": True})
        assert done.status_code == 200, done.text
        assert api["close"].calls.last.request.url.path == "/v1/tasks/t-1/close"
        undone = await http.patch(f"/api/v1/items/{row['id']}", json={"done": False})
        assert undone.status_code == 200, undone.text
        assert api["reopen"].calls.last.request.url.path == "/v1/tasks/t-1/reopen"
        undeclared = [
            await http.post(
                f"/api/v1/items/{row['id']}/body/task",
                json={
                    "line": 0,
                    "checked": True,
                    "expected_updated_at": undone.json()["updated_at"],
                },
            ),
            await http.patch(f"/api/v1/items/{row['id']}", json={"assignee": "them"}),
        ]
        assert [c.request.url.path for c in api.calls if c.request.method == "POST"] == [
            "/v1/tasks/t-1/close",
            "/v1/tasks/t-1/reopen",
        ]
    for refused in undeclared:
        assert refused.status_code == 409, refused.text
        assert refused.json()["code"] == "read_only"
        assert refused.json()["message"].startswith("Acme Tasks cannot ")


async def test_the_webhook_checks_the_signature_and_ignores_replays(
    app: tuple[AggregatorService, AsyncTestClient],
) -> None:
    _, http = app
    await _connect(http)
    body = json.dumps({"task_id": "t-1"}).encode()
    forged = await http.post(
        "/webhooks/acme",
        content=body,
        headers={SIGNATURE_HEADER: sign("wrong", body), "x-acme-delivery": "d-1"},
    )
    assert forged.status_code == 400, forged.text
    signed = {SIGNATURE_HEADER: sign("hush", body), "x-acme-delivery": "d-1"}
    with acme_api():
        accepted = await http.post("/webhooks/acme", content=body, headers=signed)
        assert accepted.status_code == 200, accepted.text
        replay = await http.post("/webhooks/acme", content=body, headers=signed)
    assert replay.status_code == 200
    assert replay.json()["ok"] is True and replay.json()["replay"] is True
    assert accepted.json()["replay"] is False


class TestAcmeConformance(SourceConformance):
    source_name = "acme"
    identity = _USER
    expected_external_ids = frozenset({"t-1", "t-2"})

    def make_source(self, cache: UnifiedCache) -> Any:
        return AcmeSource(source_context(cache, "acme", creds={"token": "tok", "user": _USER}))

    def upstream(self) -> Any:
        return acme_api()

    def failing_upstream(self) -> Any:
        return failing_acme_api()


def test_sources_names_a_new_provider_without_a_hand_kept_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NOTESMCP_SOURCES", raising=False)
    settings = Settings(_env_file=None, sources="local,acme")  # type: ignore[call-arg]
    assert bootstrap.resolve_source_names(settings) == ["local", "acme"]
    with pytest.raises(ConfigError, match="'acme'"):
        bootstrap.resolve_source_names(
            Settings(_env_file=None, sources="nosuch")  # type: ignore[call-arg]
        )
