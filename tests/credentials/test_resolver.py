import os
from pathlib import Path
from unittest.mock import patch

from notesmcp.cache.unified import UnifiedCache
from notesmcp.credentials.resolver import is_source_configured, resolve
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache


async def _store(tmp_path: Path, master_key: str | None) -> tuple[CredentialStore, UnifiedCache]:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    return CredentialStore(cache=cache, master_key=master_key), cache


FIELD = CredentialField(key="token", env_var="X_TOKEN", label="X", kind="secret", required=True)


async def test_env_wins_over_store(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, "k")
    try:
        await store.set("github", "token", "from_store")
        with patch.dict(os.environ, {"X_TOKEN": "from_env"}, clear=False):
            assert await resolve(FIELD, source="github", store=store) == "from_env"
    finally:
        await cache.close()


async def test_store_used_when_env_unset(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, "k")
    try:
        await store.set("github", "token", "from_store")
        with patch.dict(os.environ, {}, clear=True):
            assert await resolve(FIELD, source="github", store=store) == "from_store"
    finally:
        await cache.close()


async def test_returns_none_when_neither(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, "k")
    try:
        with patch.dict(os.environ, {}, clear=True):
            assert await resolve(FIELD, source="github", store=store) is None
    finally:
        await cache.close()


async def test_locked_store_falls_back_to_none(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, None)
    try:
        with patch.dict(os.environ, {}, clear=True):
            assert await resolve(FIELD, source="github", store=store) is None
    finally:
        await cache.close()


async def test_locked_store_does_not_block_env(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, None)
    try:
        with patch.dict(os.environ, {"X_TOKEN": "from_env"}, clear=False):
            assert await resolve(FIELD, source="github", store=store) == "from_env"
    finally:
        await cache.close()


REQ_A = CredentialField(key="a", env_var="X_A", label="A", kind="secret", required=True)
REQ_B = CredentialField(key="b", env_var="X_B", label="B", kind="text", required=True)
OPT_C = CredentialField(key="c", env_var="X_C", label="C", kind="text", required=False)
SCHEMA = CredentialSchema(source="github", title="GitHub", fields=(REQ_A, REQ_B, OPT_C))


async def test_is_configured_all_required_in_env(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, "k")
    try:
        with patch.dict(os.environ, {"X_A": "x", "X_B": "y"}, clear=True):
            assert await is_source_configured(SCHEMA, source="github", store=store) is True
    finally:
        await cache.close()


async def test_is_configured_missing_one_required(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, "k")
    try:
        with patch.dict(os.environ, {"X_A": "x"}, clear=True):
            assert await is_source_configured(SCHEMA, source="github", store=store) is False
    finally:
        await cache.close()


async def test_is_configured_locked_store_but_env_set(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, None)
    try:
        with patch.dict(os.environ, {"X_A": "x", "X_B": "y"}, clear=True):
            assert await is_source_configured(SCHEMA, source="github", store=store) is True
    finally:
        await cache.close()


async def test_is_configured_mixed_env_and_store(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, "k")
    try:
        await store.set("github", "b", "from_store")
        with patch.dict(os.environ, {"X_A": "x"}, clear=True):
            assert await is_source_configured(SCHEMA, source="github", store=store) is True
    finally:
        await cache.close()


async def test_is_configured_optional_field_does_not_count(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, "k")
    try:
        # Only the optional field set; required are missing.
        with patch.dict(os.environ, {"X_C": "x"}, clear=True):
            assert await is_source_configured(SCHEMA, source="github", store=store) is False
    finally:
        await cache.close()


async def test_is_configured_empty_schema(tmp_path: Path) -> None:
    store, cache = await _store(tmp_path, "k")
    try:
        empty = CredentialSchema(source="local", title="Local", fields=())
        with patch.dict(os.environ, {}, clear=True):
            assert await is_source_configured(empty, source="local", store=store) is True
    finally:
        await cache.close()
