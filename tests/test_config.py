from pathlib import Path

import pytest

from notesmcp.config import Settings


def test_defaults_load(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # no .env in CWD
    monkeypatch.setenv("HOME", str(tmp_path))
    # Ensure no NOTESMCP_* env vars leak from the runner shell
    for key in list(__import__("os").environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key, raising=False)
    s = Settings()
    assert s.storage_backend == "sqlite"
    assert s.log_level == "INFO"
    assert s.log_format == "text"
    assert s.web_host == "127.0.0.1"
    assert s.web_port == 8765


def test_env_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("NOTESMCP_WEB_PORT", "9999")
    s = Settings()
    assert s.log_level == "DEBUG"
    assert s.web_port == 9999


def test_invalid_log_level_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_LOG_LEVEL", "NOPE")
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings()


def test_resolves_display_timezone_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    s = Settings()
    assert s.display_timezone  # something gets resolved; never empty


async def test_postgres_requires_url(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "postgres")
    monkeypatch.delenv("NOTESMCP_POSTGRES_URL", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings()


async def test_postgres_pool_min_le_max(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "postgres")
    monkeypatch.setenv("NOTESMCP_POSTGRES_URL", "postgresql://a:b@h/d")
    monkeypatch.setenv("NOTESMCP_POSTGRES_POOL_MIN", "5")
    monkeypatch.setenv("NOTESMCP_POSTGRES_POOL_MAX", "2")
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings()
