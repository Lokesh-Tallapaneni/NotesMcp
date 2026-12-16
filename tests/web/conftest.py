"""Shared fixtures for web-route tests.

Provides an aggregator-backed Veloce TestClient and an authenticated variant
that holds a valid /settings session cookie.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.web.app import create_app
from tests.databases import make_cache

_TEST_PASSPHRASE = "test-master-key"


@pytest.fixture(autouse=True)
def _shell_meta_for_the_node_harness(monkeypatch: pytest.MonkeyPatch) -> None:
    """ds_harness.js gets the meta elements the shell renders (the source catalog) by default."""
    from notesmcp.services.catalog import source_catalog_json

    monkeypatch.setenv("DS_META", json.dumps({"source-catalog": source_catalog_json()}))


async def _build_aggregator(*, master_key: str | None = None) -> AggregatorService:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=master_key)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store
    )


def sign_in(client: TestClient, passphrase: str) -> None:
    """Sign ``client`` in to the dashboard; needed on this computer once managed agents exist."""
    r = client.post(
        "/settings/login", data={"passphrase": passphrase, "next": "/"}, follow_redirects=False
    )
    assert r.status_code == 303, r.text[:300]


def _attach_csrf(c: TestClient, master_key: str) -> None:
    """Derive the cookie-bound CSRF token and set it as a default header.

    Mirrors what a real browser does via the hidden form field; using the
    header form keeps existing test POST bodies unchanged.
    """
    from notesmcp.security.session import COOKIE_NAME, CSRF_HEADER, csrf_token

    cookie = c.cookies.get(COOKIE_NAME)
    c._base_headers[CSRF_HEADER] = csrf_token(cookie, master_key=master_key)


def aggregator_app() -> tuple[AggregatorService, TestClient]:
    """A local-only aggregator and a client for an app built on it."""
    svc = asyncio.run(_build_aggregator())
    return svc, TestClient(create_app(service=svc))


@pytest.fixture
def client() -> Iterator[TestClient]:
    svc, c = aggregator_app()
    yield c
    asyncio.run(svc.cache.close())


@pytest.fixture
def authed_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    svc = asyncio.run(_build_aggregator())
    c = TestClient(create_app(service=svc))
    r = c.post(
        "/settings/login",
        data={"passphrase": _TEST_PASSPHRASE, "next": "/settings"},
        follow_redirects=False,
    )
    assert r.status_code == 303, f"login fixture failed: {r.status_code} {r.text}"
    _attach_csrf(c, _TEST_PASSPHRASE)
    yield c
    asyncio.run(svc.cache.close())


@pytest.fixture
def authed_client_unlocked(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Like authed_client but builds the CredentialStore unlocked with the test master key."""
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    svc = asyncio.run(_build_aggregator(master_key=_TEST_PASSPHRASE))
    c = TestClient(create_app(service=svc))
    r = c.post(
        "/settings/login",
        data={"passphrase": _TEST_PASSPHRASE, "next": "/settings"},
        follow_redirects=False,
    )
    assert r.status_code == 303, f"login fixture failed: {r.status_code} {r.text}"
    _attach_csrf(c, _TEST_PASSPHRASE)
    yield c
    asyncio.run(svc.cache.close())


def tag_id(client: TestClient, name: str, headers: dict[str, str] | None = None) -> str:
    """The id of the tag called ``name``; tag routes address a tag by id."""
    listed = client.get("/api/v1/tags", params={"limit": 500}, headers=headers or {})
    return str(next(t["id"] for t in listed.json()["items"] if t["name"] == name))
