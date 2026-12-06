"""Settings.provider(name): a read-only typed view over the flat provider fields.

The flat fields stay the storage, so every NOTESMCP_* variable and config.toml key loads as
before; the view only reads them, and doctor redaction keeps covering every secret.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from pydantic import BaseModel

from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.doctor import _redact, secret_fields
from notesmcp.providers.context import ProviderSettings
from notesmcp.registry import lookup

REMOTE = [name for name in lookup.names() if name != "local"]


def _flat(env_var: str) -> str:
    return env_var.removeprefix("NOTESMCP_").lower()


def _settings(**values: object) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest.mark.parametrize("name", REMOTE)
def test_the_view_reads_the_flat_fields(name: str) -> None:
    settings = _settings()
    view = settings.provider(name)
    family = lookup.family(name)
    assert view.name == name
    assert view.request_timeout == getattr(settings, f"{family}_request_timeout")
    assert view.stale_secs == getattr(settings, f"{family}_stale_secs")
    assert view.cache_path == getattr(settings, f"{family}_cache_path")
    assert view.ratelimit_floor == settings.ratelimit_floor(name)


@pytest.mark.parametrize("name", REMOTE)
def test_the_view_defaults_equal_the_spec_sync_policy(name: str) -> None:
    view = _settings().provider(name)
    assert view.stale_secs == lookup.get(name).sync.stale_secs
    assert view.ratelimit_floor == lookup.get(name).sync.ratelimit_floor


@pytest.mark.parametrize("name", REMOTE)
def test_credentials_come_from_the_flat_fields(name: str) -> None:
    """Every credential is in the view; one without a flat field reads .env and config.toml."""
    every = lookup.get(name).credentials.fields
    flat = [f for f in every if _flat(f.env_var) in Settings.model_fields]
    settings = _settings(**{_flat(f.env_var): f"value-{f.key}" for f in flat})
    expected = {f.key: f"value-{f.key}" if f in flat else None for f in every}
    assert dict(settings.provider(name).credentials) == expected


def test_only_the_github_webhook_secret_has_no_flat_field() -> None:
    missing = {
        (name, f.key)
        for name in REMOTE
        for f in lookup.get(name).credentials.fields
        if _flat(f.env_var) not in Settings.model_fields
    }
    assert missing == {("github", "webhook_secret")}


def test_token_is_the_token_credential() -> None:
    settings = _settings(github_token="ghp_secret", azure_token="az_secret")
    assert settings.provider("github").token == "ghp_secret"
    assert settings.provider("azure").token == "az_secret"
    assert settings.provider("s3").token is None


def test_an_environment_value_reaches_the_view(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_GITHUB_STALE_SECS", "42")
    monkeypatch.setenv("NOTESMCP_BLOB_REQUEST_TIMEOUT", "7.5")
    monkeypatch.setenv("NOTESMCP_NOTION_RATELIMIT_FLOOR", "9")
    settings = _settings()
    assert settings.provider("github").stale_secs == 42
    assert settings.provider("gdrive").request_timeout == 7.5
    assert settings.provider("notion").ratelimit_floor == 9


def test_a_config_toml_value_reaches_the_view(
    config_toml: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path))
    (tmp_path / "config.toml").write_text(
        "azure_stale_secs = 77\nazure_org = 'contoso'\n", encoding="utf-8"
    )
    view = _settings().provider("azure")
    assert view.stale_secs == 77
    assert view.credentials["org"] == "contoso"


@pytest.mark.parametrize("name", ["blob", "nope"])
def test_a_name_that_is_not_a_provider_fails_loud(name: str) -> None:
    with pytest.raises(ConfigError):
        _settings().provider(name)


def test_local_storage_has_settings_too_since_every_provider_gets_a_context() -> None:
    view = _settings().provider("local")
    assert (view.name, view.stale_secs, dict(view.credentials), view.own) == ("local", 0, {}, None)


def test_the_view_carries_the_sync_budget() -> None:
    view = _settings(sync_max_items_per_run=7, sync_deadline_secs=9).provider("github")
    assert (view.sync_max_items_per_run, view.sync_deadline_secs) == (7, 9.0)


def test_the_view_is_read_only() -> None:
    view = _settings(github_token="t").provider("github")
    with pytest.raises(dataclasses.FrozenInstanceError):
        view.stale_secs = 1  # type: ignore[misc]
    with pytest.raises(TypeError):
        view.credentials["token"] = "other"  # type: ignore[index]


def test_the_view_does_not_print_secrets() -> None:
    view = _settings(github_token="ghp_do_not_print", github_login="octo").provider("github")
    assert "ghp_do_not_print" not in repr(view)
    assert isinstance(view, ProviderSettings)


def test_the_view_adds_nothing_to_the_settings_dump() -> None:
    assert not any(key.startswith("provider") for key in _settings().model_dump())


@pytest.mark.parametrize("name", REMOTE)
def test_doctor_redacts_every_spec_secret(name: str) -> None:
    secrets = [f for f in lookup.get(name).credentials.fields if f.kind == "secret"]
    flat = {_flat(f.env_var) for f in secrets}
    assert flat <= secret_fields()
    dumped = _redact(
        _settings(**{k: "s3cr3t" for k in flat if k in Settings.model_fields}).model_dump()
    )
    assert all(dumped[k] == "***" for k in flat if k in dumped)


def test_notions_own_settings_read_its_flat_fields() -> None:
    from notesmcp.sources.notion.settings import NotionSettings

    own = _settings(notion_parent_property="Epic").provider("notion").own
    assert own == NotionSettings(parent_property="Epic")


class _ColourSettings(BaseModel):
    colour: str = "red"
    shades: int = 1


def _with_acme_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.registry.fake_provider.spec import ACME_SPEC

    spec = dataclasses.replace(ACME_SPEC, load_settings=lambda: _ColourSettings)
    monkeypatch.setattr(lookup, "_SPECS", lookup._index((*lookup.specs(), spec)))


def test_a_provider_without_flat_fields_reads_its_own_settings_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_acme_settings(monkeypatch)
    monkeypatch.setenv("NOTESMCP_ACME_COLOUR", "blue")
    assert _settings().provider("acme").own == _ColourSettings(colour="blue")


def test_an_invalid_own_setting_fails_loud(monkeypatch: pytest.MonkeyPatch) -> None:
    _with_acme_settings(monkeypatch)
    monkeypatch.setenv("NOTESMCP_ACME_SHADES", "many")
    with pytest.raises(ConfigError, match="acme settings are not valid"):
        _settings().provider("acme")


def test_a_provider_without_its_own_settings_has_none() -> None:
    assert _settings().provider("github").own is None
