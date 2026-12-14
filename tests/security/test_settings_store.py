from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ConflictError
from notesmcp.security.settings_store import AppSettings, AppSettingsStore
from tests.databases import add_trigger, make_cache


async def _open(tmp_path: Path) -> UnifiedCache:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    return cache


async def test_default_snapshot_empty(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = AppSettingsStore(cache=cache)
        s = await store.snapshot()
        assert s.allowed_origins == ()
        assert s.allowed_ips == ()
        assert s.require_master_key_for_dashboard is False
    finally:
        await cache.close()


async def test_save_round_trip(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = AppSettingsStore(cache=cache)
        await store.save(
            AppSettings(
                allowed_origins=("http://a", "http://b"),
                allowed_ips=("192.168.1.0/24",),
                require_master_key_for_dashboard=True,
                trust_proxy_headers=True,
            )
        )
        s = await store.snapshot()
        assert s.allowed_origins == ("http://a", "http://b")
        assert s.allowed_ips == ("192.168.1.0/24",)
        assert s.require_master_key_for_dashboard is True
        assert s.trust_proxy_headers is True
    finally:
        await cache.close()


async def test_save_invalidates_cache(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = AppSettingsStore(cache=cache)
        _ = await store.snapshot()
        await store.save(AppSettings(allowed_ips=("10.0.0.0/8",)))
        assert (await store.snapshot()).allowed_ips == ("10.0.0.0/8",)
    finally:
        await cache.close()


async def test_snapshot_is_cached(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = AppSettingsStore(cache=cache)
        a = await store.snapshot()
        b = await store.snapshot()
        assert a is b
    finally:
        await cache.close()


async def test_instance_id_is_generated_once_and_survives_a_restart(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        first = await AppSettingsStore(cache=cache).instance_id()
        assert len(first) == 32 and int(first, 16) >= 0
        assert await AppSettingsStore(cache=cache).instance_id() == first
    finally:
        await cache.close()
    reopened = await _open(tmp_path)
    try:
        assert await AppSettingsStore(cache=reopened).instance_id() == first
    finally:
        await reopened.close()


async def test_two_servers_get_different_instance_ids(tmp_path: Path) -> None:
    a, b = await _open(tmp_path / "a"), await _open(tmp_path / "b")
    try:
        ids = {await AppSettingsStore(cache=c).instance_id() for c in (a, b)}
        assert len(ids) == 2
    finally:
        await a.close()
        await b.close()


async def test_saving_access_settings_keeps_the_instance_id(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = AppSettingsStore(cache=cache)
        before = await store.instance_id()
        await store.save(AppSettings(allowed_ips=("10.0.0.0/8",)))
        assert await AppSettingsStore(cache=cache).instance_id() == before
    finally:
        await cache.close()


async def test_a_failed_save_keeps_the_previous_allowlist(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        store = AppSettingsStore(cache=cache)
        await store.save(AppSettings(allowed_origins=("http://a",), allowed_ips=("10.0.0.0/8",)))
        await add_trigger(
            cache,
            name="fail_ips",
            on="BEFORE INSERT",
            table="app_settings",
            fail="disk full",
            condition="NEW.key = 'allowed_ips'",
        )
        with pytest.raises(ConflictError, match="disk full"):
            await store.save(AppSettings(allowed_origins=("http://b",), allowed_ips=("1.2.3.4",)))
        s = await AppSettingsStore(cache=cache).snapshot()
        assert s.allowed_origins == ("http://a",)
        assert s.allowed_ips == ("10.0.0.0/8",)
    finally:
        await cache.close()
