"""Credentials set in the environment, ``.env`` or ``config.toml`` reach the sources.

Before, the resolver read only the process environment and the saved store, so a token written
in ``config.toml`` or ``.env`` loaded into Settings and was then ignored: the source stayed "not
configured". A provider with no flat Settings field (a new provider) takes its credentials from
the same three places, keyed by the variable its spec declares.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.build import build_sources
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.store import CredentialStore
from notesmcp.registry import lookup
from notesmcp.services.sources import env_overrides
from tests.databases import make_cache
from tests.registry.fake_provider.spec import ACME_SPEC
from tests.test_config import _clear_notesmcp_env, _config_dir

pytestmark = pytest.mark.usefixtures("config_toml")


@pytest.fixture
def acme() -> Iterator[None]:
    with lookup.extended(ACME_SPEC):
        yield


@pytest.fixture
def clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    return tmp_path


async def _built(settings: Settings, tmp_path: Path, names: list[str]) -> dict[str, object]:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        store = CredentialStore(cache=cache, master_key="test-master-key")
        return dict(
            await build_sources(names=names, cache=cache, settings=settings, credential_store=store)
        )
    finally:
        await cache.close()


async def test_a_token_in_config_toml_configures_its_source(
    clean: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config_dir(monkeypatch, clean, 'todoist_token = "tok"\ntodoist_user_id = "u1"\n')
    built = await _built(Settings(), clean, ["todoist"])
    assert not isinstance(built["todoist"], UnconfiguredSource)


async def test_a_token_in_env_file_configures_its_source(
    clean: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config_dir(monkeypatch, clean, None)
    (clean / ".env").write_text(
        "NOTESMCP_TODOIST_TOKEN=tok\nNOTESMCP_TODOIST_USER_ID=u1\n", encoding="utf-8"
    )
    built = await _built(Settings(), clean, ["todoist"])
    assert not isinstance(built["todoist"], UnconfiguredSource)


@pytest.mark.usefixtures("acme")
def test_a_provider_without_flat_fields_reads_env_file_then_config_toml(
    clean: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config_dir(monkeypatch, clean, 'acme_token = "from-toml"\nacme_user = "toml-user"\n')
    (clean / ".env").write_text("NOTESMCP_ACME_TOKEN=from-dotenv\n", encoding="utf-8")
    settings = Settings()
    assert settings.configured_credential("NOTESMCP_ACME_TOKEN") == "from-dotenv"
    assert settings.configured_credential("NOTESMCP_ACME_USER") == "toml-user"
    monkeypatch.setenv("NOTESMCP_ACME_TOKEN", "from-environment")
    assert settings.configured_credential("NOTESMCP_ACME_TOKEN") == "from-environment"
    assert settings.provider("acme").credentials["token"] == "from-environment"


@pytest.mark.usefixtures("acme")
def test_provider_credentials_never_reach_a_settings_dump(
    clean: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config_dir(monkeypatch, clean, 'acme_token = "secret-value"\n')
    settings = Settings()
    assert "secret-value" not in repr(settings)
    assert "secret-value" not in str(settings.model_dump())


@pytest.mark.usefixtures("acme")
def test_a_provider_credential_in_config_toml_must_be_text(
    clean: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config_dir(monkeypatch, clean, "acme_token = 5\n")
    with pytest.raises(ConfigError, match="acme_token"):
        Settings()


def test_an_unknown_config_toml_key_is_still_refused(
    clean: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config_dir(monkeypatch, clean, 'acme_token = "x"\n')
    with pytest.raises(ConfigError, match="acme_token"):
        Settings()


def test_the_settings_page_reports_a_config_toml_value_as_overriding(
    clean: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config_dir(monkeypatch, clean, 'todoist_token = "tok"\n')
    schema = lookup.get("todoist").credentials
    assert env_overrides(schema, Settings()) == ["token"]


POSIX_MODES = pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX file modes")


@POSIX_MODES
@pytest.mark.parametrize(("mode", "warned"), [(0o644, True), (0o600, False)])
def test_a_token_in_a_config_toml_others_can_read_is_warned_about(
    clean: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    mode: int,
    warned: bool,
) -> None:
    path = _config_dir(monkeypatch, clean, 'todoist_token = "tok"\n')
    path.chmod(mode)
    with caplog.at_level(logging.WARNING, logger="notesmcp.config"):
        Settings()
    hits = [r for r in caplog.records if r.getMessage() == "config_toml_readable_by_others"]
    assert bool(hits) is warned
    if warned:
        assert hits[0].__dict__["fix"] == f"chmod 600 {path}"


@POSIX_MODES
def test_a_config_toml_without_a_secret_is_not_warned_about(
    clean: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _config_dir(monkeypatch, clean, "web_port = 8765\n").chmod(0o644)
    with caplog.at_level(logging.WARNING, logger="notesmcp.config"):
        Settings()
    assert "config_toml_readable_by_others" not in caplog.text
