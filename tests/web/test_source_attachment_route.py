"""The per-source attachment route serves any provider with the capability; Azure keeps its path."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Mapping
from types import MappingProxyType
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.registry import Capability, Display, ProviderSpec, SyncPolicy, lookup
from notesmcp.sources._remote_attachments import remote_attachments
from notesmcp.sources.base import BaseSource
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
GUID = "0f8fad5b-d9cb-469f-a165-70867728950e"
_SCHEMA = CredentialSchema(source="fakefile", title="Fake Files", fields=())


class _FakeFileSource(BaseSource):
    name = "fakefile"
    is_remote = True
    CREDENTIAL_SCHEMA = _SCHEMA

    def __init__(self) -> None:
        self.fetched: list[str] = []

    @staticmethod
    def extract_attachments(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [
            {"name": n, "size": None, "href": f"/files/{n}", "from": "fakefile"}
            for n in payload.get("files") or []
        ]

    @staticmethod
    def check_attachment_id(attachment_id: str) -> str | None:
        return None if attachment_id.startswith("f-") else "expected an id starting with f-"

    async def fetch_attachment(self, attachment_id: str) -> tuple[bytes, str]:
        self.fetched.append(attachment_id)
        return PNG, "application/octet-stream"


_SPEC = ProviderSpec(
    name="fakefile",
    title="Fake Files",
    display=Display(short_code="FF"),
    credentials=_SCHEMA,
    load_source=lambda: _FakeFileSource,
    sync=SyncPolicy(stale_secs=60, ratelimit_floor=0),
    capabilities=frozenset({Capability.ATTACHMENTS, Capability.FETCH_ATTACHMENT}),
)


class _FakeAzure:
    async def fetch_attachment(self, attachment_id: str) -> tuple[bytes, str]:
        return PNG, "application/octet-stream"


@pytest.fixture
def agg(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setattr(lookup, "_SPECS", MappingProxyType({**lookup._SPECS, "fakefile": _SPEC}))
    service = asyncio.run(_build_aggregator())
    yield service
    asyncio.run(service.cache.close())


def _client(agg: Any) -> TestClient:
    return TestClient(create_app(service=agg))


def test_a_fake_provider_serves_its_attachment_on_the_generic_route(agg: Any) -> None:
    fake = _FakeFileSource()
    agg._sources["fakefile"] = fake
    response = _client(agg).get("/api/v1/sources/fakefile/attachment/f-1")
    assert response.status_code == 200 and response.content == PNG
    assert response.headers["content-type"] == "image/png"
    assert response.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert fake.fetched == ["f-1"]


def test_the_provider_validates_its_own_attachment_id(agg: Any) -> None:
    agg._sources["fakefile"] = _FakeFileSource()
    response = _client(agg).get("/api/v1/sources/fakefile/attachment/bad")
    assert response.status_code == 400
    assert response.json() == {
        "code": "invalid_attachment_id",
        "message": "expected an id starting with f-",
    }


def test_a_provider_without_the_capability_has_no_attachments(agg: Any) -> None:
    response = _client(agg).get(f"/api/v1/sources/local/attachment/{GUID}")
    assert response.status_code == 404
    assert response.json()["code"] == "attachments_unsupported"


def test_an_unconfigured_provider_answers_503(agg: Any) -> None:
    agg._sources["fakefile"] = UnconfiguredSource(name="fakefile", schema=_SCHEMA)
    response = _client(agg).get("/api/v1/sources/fakefile/attachment/f-1")
    assert response.status_code == 503
    assert response.json() == {
        "code": "source_unconfigured",
        "message": "fakefile source not configured",
    }


def test_the_azure_path_and_the_generic_path_serve_the_same_bytes(agg: Any) -> None:
    agg._sources["azure"] = _FakeAzure()
    client = _client(agg)
    alias = client.get(f"/api/v1/sources/azure/attachment/{GUID}")
    generic = client.get(f"/api/v1/sources/azure/attachment/{GUID.upper()}")
    assert alias.status_code == generic.status_code == 200
    assert alias.content == generic.content == PNG


def test_the_azure_alias_keeps_its_error_bodies(agg: Any) -> None:
    agg._sources["azure"] = UnconfiguredSource(name="azure", schema=lookup.get("azure").credentials)
    client = _client(agg)
    assert client.get("/api/v1/sources/azure/attachment/nope").json() == {
        "code": "invalid_attachment_id",
        "message": "expected a UUID",
    }
    unconfigured = client.get(f"/api/v1/sources/azure/attachment/{GUID}")
    assert unconfigured.status_code == 503
    assert unconfigured.json() == {
        "code": "azure_unconfigured",
        "message": "azure source not configured",
    }


def test_remote_attachments_come_from_the_providers_hook(agg: Any) -> None:
    assert [a["name"] for a in remote_attachments("fakefile", {"files": ["a", "b"]})] == ["a", "b"]
    assert remote_attachments("github", {"files": ["a"]}) == []
    assert remote_attachments("no-such-source", {"files": ["a"]}) == []
