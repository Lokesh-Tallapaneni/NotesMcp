"""The security switches are settings: .env and config.toml set them as the environment does.

They were read from os.environ only, so NOTESMCP_REQUIRE_AUTH=1 in .env was silently ignored
(loopback stayed keyless) and require_auth in config.toml stopped startup as unknown (S9-01).
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator


def _keyless_status() -> int:
    app = create_app(service=asyncio.run(_build_aggregator()))
    return TestClient(app).get("/api/v1/projects").status_code


def test_require_auth_in_the_env_file_demands_a_key_from_loopback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("NOTESMCP_REQUIRE_AUTH=1\n", encoding="utf-8")
    assert _keyless_status() == 401


@pytest.mark.usefixtures("config_toml")
def test_require_auth_in_config_toml_demands_a_key_from_loopback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path))
    (tmp_path / "config.toml").write_text("require_auth = true\n", encoding="utf-8")
    assert _keyless_status() == 401


def test_the_environment_still_wins_over_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("NOTESMCP_REQUIRE_AUTH=1\n", encoding="utf-8")
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "0")
    assert _keyless_status() == 200


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("NOTESMCP_ALLOW_UNAUTHENTICATED_API", "1"),
        ("NOTESMCP_DISABLE_GATING", "1"),
        ("NOTESMCP_TRUSTED_PROXIES", "10.0.0.5"),
        ("NOTESMCP_TRUST_PROXY_HEADERS", "1"),
        ("NOTESMCP_ALLOWED_HOSTS", "notes.example.com"),
    ],
)
def test_a_switch_that_widens_trust_is_refused_in_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """An old .env that set it was ignored; honouring it on upgrade would open the server or
    believe a peer it never believed."""
    from notesmcp.config import Settings
    from notesmcp.core.errors import ConfigError

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(f"{name}={value}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="process environment only"):
        Settings()


@pytest.mark.usefixtures("config_toml")
@pytest.mark.parametrize(
    "line", ["disable_gating = true", 'trusted_proxies = "10.0.0.5"', "trust_proxy_headers = true"]
)
def test_a_switch_that_widens_trust_is_refused_in_config_toml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str
) -> None:
    from notesmcp.config import Settings
    from notesmcp.core.errors import ConfigError

    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path))
    (tmp_path / "config.toml").write_text(f"{line}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="process environment only"):
        Settings()


def test_a_switch_that_opens_the_server_still_works_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp.config import Settings

    monkeypatch.setenv("NOTESMCP_ALLOW_UNAUTHENTICATED_API", "1")
    assert Settings().allow_unauthenticated_api is True
