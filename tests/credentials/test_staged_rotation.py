"""A rotation that stopped between staging and the swap is settled from what is on disk."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.bootstrap import build_service
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.credentials import master_key as mk
from notesmcp.credentials import rotation
from notesmcp.credentials.rotation import reconcile_staged_rotation
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache


@pytest.fixture
def config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "config"
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(directory))
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    mk.stage_rotation(new_key="old-key", config_dir=directory)
    mk.commit_rotation(config_dir=directory)
    return directory


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    unified = make_cache(str(tmp_path / "notes.db"))
    await unified.open()
    await unified.migrate()
    yield unified
    await unified.close()


async def _save_secret(cache: UnifiedCache, key: str) -> None:
    await CredentialStore(cache=cache, master_key=key).set("github", "token", "secret")


def _store(cache: UnifiedCache) -> CredentialStore:
    return CredentialStore(cache=cache, master_key="old-key")


async def test_no_staged_key_is_normal(config_dir: Path, cache: UnifiedCache) -> None:
    await _save_secret(cache, "old-key")
    assert await reconcile_staged_rotation(_store(cache), config_dir) == "normal"
    assert mk.read_existing(config_dir=config_dir) == "old-key"


async def test_a_rotation_that_never_committed_drops_the_staged_key(
    config_dir: Path, cache: UnifiedCache
) -> None:
    await _save_secret(cache, "old-key")
    mk.stage_rotation(new_key="new-key", config_dir=config_dir)
    assert await reconcile_staged_rotation(_store(cache), config_dir) == "not_committed"
    assert not (config_dir / "master.key.new").exists()
    assert mk.read_existing(config_dir=config_dir) == "old-key"


async def test_a_committed_rotation_promotes_the_staged_key(
    config_dir: Path, cache: UnifiedCache
) -> None:
    await _save_secret(cache, "new-key")
    mk.stage_rotation(new_key="new-key", config_dir=config_dir)
    assert await reconcile_staged_rotation(_store(cache), config_dir) == "promoted"
    assert not (config_dir / "master.key.new").exists()
    assert mk.read_existing(config_dir=config_dir) == "new-key"


async def test_a_store_neither_key_reads_refuses_and_deletes_nothing(
    config_dir: Path, cache: UnifiedCache
) -> None:
    await _save_secret(cache, "third-key")
    mk.stage_rotation(new_key="new-key", config_dir=config_dir)
    with pytest.raises(ConfigError) as refused:
        await reconcile_staged_rotation(_store(cache), config_dir)
    assert str(config_dir / "master.key") in str(refused.value)
    assert str(config_dir / "master.key.new") in str(refused.value)
    assert mk.read_existing(config_dir=config_dir) == "old-key"
    assert (config_dir / "master.key.new").read_text(encoding="utf-8").strip() == "new-key"


async def test_an_empty_store_drops_the_staged_key(config_dir: Path, cache: UnifiedCache) -> None:
    mk.stage_rotation(new_key="new-key", config_dir=config_dir)
    assert await reconcile_staged_rotation(_store(cache), config_dir) == "empty_discarded"
    assert not (config_dir / "master.key.new").exists()
    assert mk.read_existing(config_dir=config_dir) == "old-key"


async def test_an_empty_store_promotes_during_a_rotation_request(
    config_dir: Path, cache: UnifiedCache
) -> None:
    mk.stage_rotation(new_key="new-key", config_dir=config_dir)
    state = await reconcile_staged_rotation(_store(cache), config_dir, promote_when_empty=True)
    assert state == "empty_promoted"
    assert not (config_dir / "master.key.new").exists()
    assert mk.read_existing(config_dir=config_dir) == "new-key"


def test_reconcile_uses_only_the_stores_public_methods() -> None:
    source = Path(rotation.__file__).read_text(encoding="utf-8")
    assert "store._" not in source


async def test_startup_promotes_a_committed_rotation(
    tmp_path: Path, config_dir: Path, cache: UnifiedCache
) -> None:
    await _save_secret(cache, "new-key")
    await cache.close()  # one server per database: the one starting up must be the only one
    mk.stage_rotation(new_key="new-key", config_dir=config_dir)
    service, master_key = await build_service(Settings(sqlite_path=tmp_path / "notes.db"))
    try:
        assert master_key.value == "new-key"
        assert not (config_dir / "master.key.new").exists()
        reader = CredentialStore(cache=service.cache, master_key=master_key.value)
        assert await reader.get("github", "token") == "secret"
    finally:
        await service.close()
        await service.cache.close()


async def test_startup_refuses_when_neither_key_reads(
    tmp_path: Path, config_dir: Path, cache: UnifiedCache
) -> None:
    await _save_secret(cache, "third-key")
    await cache.close()
    mk.stage_rotation(new_key="new-key", config_dir=config_dir)
    with pytest.raises(ConfigError, match="decrypts the stored credentials"):
        await build_service(Settings(sqlite_path=tmp_path / "notes.db"))
    assert (config_dir / "master.key").exists()
    assert (config_dir / "master.key.new").exists()
