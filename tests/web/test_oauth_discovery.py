"""The documents an MCP client reads to find where to sign in, only with a usable https address."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.config import Settings
from notesmcp.web.app import create_app
from tests.oauth_helpers import PUBLIC_URL, RESOURCE
from tests.web.conftest import _build_aggregator

_RESOURCE_DOCS = [
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-protected-resource/mcp",
]
_SERVER_DOC = "/.well-known/oauth-authorization-server"


def _client(public_url: str | None) -> Iterator[TestClient]:
    svc = asyncio.run(_build_aggregator())
    yield TestClient(create_app(service=svc, settings=Settings(public_url=public_url)))
    asyncio.run(svc.cache.close())


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield from _client(PUBLIC_URL)


@pytest.fixture(params=[None, "http://n.example", "https://n.example/notes"])
def off(request: pytest.FixtureRequest) -> Iterator[TestClient]:
    yield from _client(request.param)


@pytest.mark.parametrize("path", _RESOURCE_DOCS)
def test_resource_document_names_this_server(client: TestClient, path: str) -> None:
    r = client.get(path, headers={"Host": "evil.example"})
    assert r.status_code == 200
    assert r.json() == {
        "resource": RESOURCE,
        "authorization_servers": [PUBLIC_URL],
        "scopes_supported": ["read", "write"],
        "bearer_methods_supported": ["header"],
    }


def test_server_document(client: TestClient) -> None:
    doc = client.get(_SERVER_DOC, headers={"Host": "evil.example"}).json()
    assert doc["issuer"] == PUBLIC_URL
    assert doc["authorization_endpoint"] == f"{PUBLIC_URL}/authorize"
    assert doc["token_endpoint"] == f"{PUBLIC_URL}/token"
    assert doc["registration_endpoint"] == f"{PUBLIC_URL}/register"
    assert doc["code_challenge_methods_supported"] == ["S256"]
    assert doc["scopes_supported"] == ["read", "write"]


@pytest.mark.parametrize("path", [*_RESOURCE_DOCS, _SERVER_DOC, "/authorize"])
def test_no_usable_address_means_no_oauth(off: TestClient, path: str) -> None:
    assert off.get(path).status_code == 404
    assert (
        off.post("/register", json={"redirect_uris": ["https://a.example/cb"]}).status_code == 404
    )


def test_starting_with_oauth_on_logs_no_warning(caplog: pytest.LogCaptureFixture) -> None:
    svc = asyncio.run(_build_aggregator())
    caplog.clear()
    create_app(service=svc, settings=Settings(public_url=PUBLIC_URL))
    assert [r.getMessage() for r in caplog.records if "route name" in r.getMessage()] == []
    asyncio.run(svc.cache.close())
