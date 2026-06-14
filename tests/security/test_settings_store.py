from pathlib import Path

from notesmcp.cache.unified import UnifiedCache
from notesmcp.security.settings_store import AppSettings, AppSettingsStore


async def _open(tmp_path: Path) -> UnifiedCache:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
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
