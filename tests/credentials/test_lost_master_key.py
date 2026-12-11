"""A server started with a different master key than the one that saved the credentials.

Notes, tasks, API keys and the sign-in password do not depend on the master key. Only the
credentials saved for sources do, so losing the key must cost exactly those and nothing else:
the server still starts, the affected sources ask for their credentials again, and entering
them again works.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources._catalog import get_source
from notesmcp.web.app import create_app
from tests.databases import make_cache
from tests.web.conftest import _attach_csrf

OLD_KEY = "the-key-that-was-lost"
NEW_KEY = "the-key-made-after-losing-it"


async def _fill_required(store: CredentialStore, source: str, value: str) -> None:
    schema = get_source(source).cls.CREDENTIAL_SCHEMA  # type: ignore[union-attr]
    for field in schema.required_fields():
        await store.set(source, field.key, value)


@pytest.fixture
async def cache(tmp_path: Path):  # type: ignore[no-untyped-def]
    cache = make_cache(str(tmp_path / "notes.db"))
    await cache.open()
    await cache.migrate()
    yield cache
    await cache.close()


async def test_the_server_still_builds_its_sources_with_a_different_key(
    cache: UnifiedCache,
) -> None:
    await _fill_required(CredentialStore(cache=cache, master_key=OLD_KEY), "github", "old-secret")
    sources = await build_sources(
        names=["local", "github"],
        cache=cache,
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=NEW_KEY),
    )
    assert isinstance(sources["github"], UnconfiguredSource)
    assert "local" in sources


async def test_entering_the_credentials_again_replaces_the_unreadable_ones(
    cache: UnifiedCache,
) -> None:
    await _fill_required(CredentialStore(cache=cache, master_key=OLD_KEY), "github", "old-secret")
    new = CredentialStore(cache=cache, master_key=NEW_KEY)
    await _fill_required(new, "github", "fresh-secret")
    schema = get_source("github").cls.CREDENTIAL_SCHEMA  # type: ignore[union-attr]
    first = next(iter(schema.required_fields()))
    assert await new.get("github", first.key) == "fresh-secret"


def test_the_sources_settings_page_still_loads_and_shows_the_fields_as_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", NEW_KEY)

    async def build() -> AggregatorService:
        cache = make_cache(str(tmp_path / "web.db"))
        await cache.open()
        await cache.migrate()
        await _fill_required(CredentialStore(cache=cache, master_key=OLD_KEY), "github", "old")
        store = CredentialStore(cache=cache, master_key=NEW_KEY)
        settings = Settings()
        sources = await build_sources(
            names=["local", "github"], cache=cache, settings=settings, credential_store=store
        )
        return AggregatorService(
            cache=cache, sources=sources, settings=settings, credential_store=store
        )

    client = TestClient(create_app(service=asyncio.run(build())))
    signed_in = client.post("/settings/login", data={"passphrase": NEW_KEY}, follow_redirects=False)
    assert signed_in.status_code == 303
    _attach_csrf(client, NEW_KEY)
    headers = {"X-Requested-With": "NotesMCP"}

    listed = client.get("/api/v1/settings/sources", headers=headers)
    assert listed.status_code == 200
    github = next(c for c in listed.json()["sources"] if c["name"] == "github")
    assert {f["state"] for f in github["fields"]} == {"unset"}

    saved = client.post("/api/v1/settings/sources/github", json={"values": {}}, headers=headers)
    assert saved.status_code < 500
