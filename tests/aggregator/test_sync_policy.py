"""Stale seconds and the rate-limit floor come from each spec's SyncPolicy; set flat fields win."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path

import pytest

from notesmcp.aggregator import sync as sync_module
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.store import CredentialStore
from notesmcp.registry import SyncPolicy, lookup

_BLOB = {"dropbox", "s3", "gdrive"}


@pytest.fixture(autouse=True)
def _clean_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))


def _old_stale(settings: Settings, name: str) -> int:
    """stale_secs_for before the registry (sync.py at a3d0cffa)."""
    if name == "local":
        return 0
    value = getattr(settings, f"{'blob' if name in _BLOB else name}_stale_secs", None)
    return 900 if value is None else int(value)


def _old_floor(settings: Settings, name: str) -> int:
    """Settings.ratelimit_floor before the registry (config.py at a3d0cffa)."""
    field = f"{name}_ratelimit_floor"
    value = type(settings).model_fields.get(field) and getattr(settings, field)
    return int(value or 0)


async def _service(tmp_path: Path, settings: Settings) -> tuple[AggregatorService, UnifiedCache]:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    svc = AggregatorService(
        cache=cache,
        sources={},
        settings=settings,
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    return svc, cache


@pytest.mark.parametrize("name", lookup.names())
async def test_effective_values_equal_todays_for_every_builtin(tmp_path: Path, name: str) -> None:
    settings = Settings()
    svc, cache = await _service(tmp_path, settings)
    try:
        assert svc.stale_secs_for(name) == _old_stale(settings, name)
        assert settings.ratelimit_floor(name) == _old_floor(settings, name)
    finally:
        await cache.close()


@pytest.mark.parametrize("name", [n for n in lookup.names() if n != "local"])
def test_policy_values_equal_the_flat_defaults(name: str) -> None:
    settings = Settings()
    assert settings.stale_secs(name) == lookup.get(name).sync.stale_secs
    assert settings.ratelimit_floor(name) == lookup.get(name).sync.ratelimit_floor


def test_a_set_flat_field_overrides_the_policy() -> None:
    settings = Settings(github_stale_secs=5, blob_stale_secs=7, github_ratelimit_floor=0)
    assert settings.stale_secs("github") == 5
    assert settings.stale_secs("s3") == 7
    assert settings.ratelimit_floor("github") == 0
    assert settings.stale_secs("notion") == lookup.get("notion").sync.stale_secs


def test_a_flat_field_set_in_the_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_AZURE_STALE_SECS", "11")
    monkeypatch.setenv("NOTESMCP_AZURE_RATELIMIT_FLOOR", "3")
    settings = Settings()
    assert (settings.stale_secs("azure"), settings.ratelimit_floor("azure")) == (11, 3)


def test_an_unset_flat_field_reads_the_spec(monkeypatch: pytest.MonkeyPatch) -> None:
    real_get = lookup.get
    changed = dataclasses.replace(
        real_get("github"), sync=SyncPolicy(stale_secs=42, ratelimit_floor=9)
    )
    monkeypatch.setattr(lookup, "get", lambda n: changed if n == "github" else real_get(n))
    settings = Settings()
    assert (settings.stale_secs("github"), settings.ratelimit_floor("github")) == (42, 9)


@pytest.mark.parametrize("method", ["stale_secs", "ratelimit_floor"])
def test_an_unknown_source_is_a_config_error(method: str) -> None:
    with pytest.raises(ConfigError, match="unknown provider 'nope'"):
        getattr(Settings(), method)("nope")


async def test_the_collaborator_refuses_an_unknown_source(tmp_path: Path) -> None:
    svc, cache = await _service(tmp_path, Settings())
    try:
        with pytest.raises(ConfigError):
            svc.stale_secs_for("nope")
    finally:
        await cache.close()


def test_no_silent_defaults_remain() -> None:
    assert not hasattr(sync_module, "DEFAULT_STALE_SECS")
    assert not hasattr(sync_module, "_STALE_SETTING_ALIASES")
