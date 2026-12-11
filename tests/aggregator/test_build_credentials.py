from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.build import build_sources
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache


async def _setup(tmp_path: Path) -> tuple[UnifiedCache, CredentialStore, Settings]:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    store = CredentialStore(cache=cache, master_key="k")
    return cache, store, Settings(sqlite_path=tmp_path / "u.db")


@pytest.mark.asyncio
async def test_local_in_registry(tmp_path: Path) -> None:
    cache, store, settings = await _setup(tmp_path)
    try:
        sources = await build_sources(
            names=["local"], cache=cache, settings=settings, credential_store=store
        )
        assert sources["local"].name == "local"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_dropbox_in_registry(tmp_path: Path) -> None:
    cache, store, settings = await _setup(tmp_path)
    await store.set("dropbox", "token", "abc")
    try:
        sources = await build_sources(
            names=["dropbox"], cache=cache, settings=settings, credential_store=store
        )
        assert sources["dropbox"].name == "dropbox"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_s3_in_registry(tmp_path: Path) -> None:
    cache, store, settings = await _setup(tmp_path)
    for k, v in {
        "bucket": "b",
        "region": "us-east-1",
        "access_key_id": "k",
        "secret_access_key": "s",
    }.items():
        await store.set("s3", k, v)
    try:
        sources = await build_sources(
            names=["s3"], cache=cache, settings=settings, credential_store=store
        )
        assert sources["s3"].name == "s3"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_gdrive_in_registry(tmp_path: Path) -> None:
    cache, store, settings = await _setup(tmp_path)
    await store.set("gdrive", "token", "ref")
    await store.set("gdrive", "file_id", "fid")
    try:
        sources = await build_sources(
            names=["gdrive"], cache=cache, settings=settings, credential_store=store
        )
        assert sources["gdrive"].name == "gdrive"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_unconfigured_github_returns_stub(tmp_path: Path) -> None:
    cache, store, settings = await _setup(tmp_path)
    try:
        with patch.dict(os.environ, {}, clear=True):
            sources = await build_sources(
                names=["github"], cache=cache, settings=settings, credential_store=store
            )
        assert isinstance(sources["github"], UnconfiguredSource)
        assert sources["github"].name == "github"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_configured_github_returns_real_instance(tmp_path: Path) -> None:
    cache, store, settings = await _setup(tmp_path)
    for k, v in {"token": "ghp_test", "login": "octo", "owners": "octo"}.items():
        await store.set("github", k, v)
    try:
        with patch.dict(os.environ, {}, clear=True):
            sources = await build_sources(
                names=["github"], cache=cache, settings=settings, credential_store=store
            )
        assert not isinstance(sources["github"], UnconfiguredSource)
        assert sources["github"].name == "github"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_unconfigured_dropbox_returns_stub(tmp_path: Path) -> None:
    cache, store, settings = await _setup(tmp_path)
    try:
        with patch.dict(os.environ, {}, clear=True):
            sources = await build_sources(
                names=["dropbox"], cache=cache, settings=settings, credential_store=store
            )
        assert isinstance(sources["dropbox"], UnconfiguredSource)
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_blob_name_rejected_post_split(tmp_path: Path) -> None:
    cache, store, settings = await _setup(tmp_path)
    try:
        with pytest.raises(ConfigError) as ei:
            await build_sources(
                names=["blob"], cache=cache, settings=settings, credential_store=store
            )
        assert "blob" in str(ei.value)
    finally:
        await cache.close()


async def _store_bad_s3(store: CredentialStore) -> None:
    for k, v in {
        "bucket": "b",
        "region": "not a region/..",
        "access_key_id": "k",
        "secret_access_key": "s",
    }.items():
        await store.set("s3", k, v)


@pytest.mark.asyncio
async def test_a_source_that_cannot_be_built_does_not_stop_the_others(tmp_path: Path) -> None:
    cache, store, settings = await _setup(tmp_path)
    await _store_bad_s3(store)
    try:
        sources = await build_sources(
            names=["local", "s3"], cache=cache, settings=settings, credential_store=store
        )
        assert sources["local"].name == "local"
        assert isinstance(sources["s3"], UnconfiguredSource)
        status = sources["s3"].sync_state()
        assert status.last_error and "region" in status.last_error
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_the_local_source_failing_to_build_still_stops_startup(tmp_path: Path) -> None:
    cache, store, settings = await _setup(tmp_path)
    from notesmcp.sources.local.source import LocalSource

    async def broken(*args: object) -> None:
        raise ConfigError("local store unreadable")

    try:
        with (
            patch.object(LocalSource, "from_context", broken),
            pytest.raises(ConfigError, match="unreadable"),
        ):
            await build_sources(
                names=["local"], cache=cache, settings=settings, credential_store=store
            )
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_a_foreign_build_error_shows_its_type_and_never_its_text(tmp_path: Path) -> None:
    cache, store, settings = await _setup(tmp_path)
    await _store_bad_s3(store)
    from notesmcp.sources.blob.source import S3Source

    async def leaky(*args: object) -> None:
        raise RuntimeError("GET https://bucket.example/?X-Amz-Signature=secret-sig failed")

    try:
        with patch.object(S3Source, "from_context", leaky):
            sources = await build_sources(
                names=["local", "s3"], cache=cache, settings=settings, credential_store=store
            )
        assert sources["s3"].sync_state().last_error == "build failed: RuntimeError"
    finally:
        await cache.close()
