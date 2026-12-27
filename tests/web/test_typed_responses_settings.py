"""The settings routes, and the keys and credentials the Settings page manages, publish named
response fields (docs/api-schema-gaps.md)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web._openapi import fields, list_item, response_schema
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1"

ENV = {"field", "env_var"}
CASES: list[tuple[str, str, set[str]]] = [
    ("/settings/sources", "get", {"locked", "items", "next_cursor", "limit", "total"}),
    (
        "/sources/{name}/credentials",
        "put",
        {"ok", "latency_ms", "cleared", "warnings", "env_overrides"},
    ),
    (
        "/sources/{name}/credentials",
        "delete",
        {"ok", "removed_fields", "items_purged", "items_kept", "configured", "env_overrides"},
    ),
    ("/settings/mcp", "get", {"toolset", "core_tools", "http_config", "stdio_config"}),
    ("/api-keys/ai", "get", {"clients", "group_choices"}),
    (
        "/api-keys/ai",
        "post",
        {"client", "title", "where", "format", "text", "key_prefix", "kept", "note"},
    ),
    (
        "/api-keys/phone",
        "post",
        {"reachable", "address", "link", "qr_svg", "key_prefix"},
    ),
    ("/api-keys/phone", "get", {"reachable", "address"}),
    (
        "/settings/security",
        "get",
        {
            "allowed_origins",
            "allowed_ips",
            "require_master_key_for_dashboard",
            "trust_proxy_headers",
        },
    ),
    (
        "/settings/security",
        "put",
        {
            "allowed_origins",
            "allowed_ips",
            "require_master_key_for_dashboard",
            "trust_proxy_headers",
        },
    ),
    ("/settings/me", "get", {"name"}),
    ("/settings/me", "put", {"name"}),
    (
        "/api-keys",
        "get",
        {"items", "next_cursor", "limit", "total", "fence_notice", "group_choices"},
    ),
    ("/api-keys", "post", {"prefix", "label", "token", "kind"}),
    ("/api-keys/{prefix}", "delete", set()),
    ("/settings/sessions", "delete", set()),
    ("/settings/sign-in-password", "get", {"set"}),
    ("/settings/sign-in-password", "put", {"ok", "relogin"}),
    ("/settings/master-key", "get", {"source", "path"}),
    ("/settings/master-key", "post", {"ok", "relogin"}),
]


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


@pytest.fixture(scope="module")
def spec(client: TestClient) -> dict[str, Any]:
    out: dict[str, Any] = client.get("/openapi.json").json()
    return out


@pytest.mark.parametrize(
    ("path", "method", "expected"), CASES, ids=[f"{m} {p}" for p, m, _ in CASES]
)
def test_every_settings_route_names_its_fields(
    spec: dict[str, Any], path: str, method: str, expected: set[str]
) -> None:
    schema = response_schema(spec, f"{API}{path}", method)
    assert set(fields(spec, schema)) == expected


def test_the_nested_entries_name_their_fields(spec: dict[str, Any]) -> None:
    sources = response_schema(spec, f"{API}/settings/sources", "get")
    card = list_item(spec, fields(spec, sources)["items"])
    assert set(fields(spec, card)) == {"name", "title", "kind", "fields"}
    field = fields(spec, list_item(spec, fields(spec, card)["fields"]))
    assert set(field) == {"key", "label", "kind", "required", "help", "env_var", "state"}
    keys = response_schema(spec, f"{API}/api-keys", "get")
    key = fields(spec, list_item(spec, fields(spec, keys)["items"]))
    assert set(key) == {
        "prefix",
        "label",
        "scope",
        "kind",
        "created_at",
        "last_used_at",
        "expires_at",
        "revoked_at",
        "expired",
        "projects",
        "action_groups",
        "reach",
        "phone",
        "device_name",
    }
    clients = response_schema(spec, f"{API}/api-keys/ai", "get")
    one = fields(spec, list_item(spec, fields(spec, clients)["clients"]))
    assert set(one) == {"id", "title", "where", "local_text"}


def test_the_answers_are_unchanged(client: TestClient) -> None:
    from notesmcp.security import api_keys as ak

    token = asyncio.run(ak.mint(client.app.state.service.cache, label="admin", scope="admin")).token
    H = {"X-Requested-With": "NotesMCP", "Authorization": f"Bearer {token}"}
    assert set(client.get(f"{API}/settings/me", headers=H).json()) == {"name"}
    assert set(client.get(f"{API}/settings/mcp", headers=H).json()) >= {"toolset", "core_tools"}
    assert {c["id"] for c in client.get(f"{API}/api-keys/ai", headers=H).json()["clients"]}
    minted = client.post(
        f"{API}/api-keys", json={"label": "t", "scope": "read", "kind": "agent"}, headers=H
    ).json()
    assert set(minted) == {"prefix", "label", "token", "kind"}
    listed = client.get(f"{API}/api-keys", headers=H).json()["items"]
    assert any(k["prefix"] == minted["prefix"] for k in listed)
    assert client.delete(f"{API}/api-keys/{minted['prefix']}", headers=H).status_code == 204
    assert "items" in client.get(f"{API}/settings/sources", headers=H).json()
