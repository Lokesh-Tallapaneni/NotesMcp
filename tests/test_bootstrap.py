import os
from pathlib import Path
from unittest.mock import patch

import pytest

from notesmcp.adapters.postgres.adapter import PostgresAdapter
from notesmcp.bootstrap import _resolve_source_names, build_adapter, build_service
from notesmcp.config import Settings


async def test_build_service_with_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    s = Settings(sqlite_path=tmp_path / "notes.db")
    svc, _ = await build_service(s)
    item = await svc.add_item(title="hi")
    assert item.title == "hi"


def test_default_sources_is_all_eight(tmp_path: Path) -> None:
    """No NOTESMCP_SOURCES and no NOTESMCP_STORAGE_BACKEND → register all 8."""
    env_clear = {k: v for k, v in os.environ.items() if not k.startswith("NOTESMCP_")}
    with patch.dict(os.environ, env_clear, clear=True):
        s = Settings(sqlite_path=tmp_path / "notes.db")
        names = _resolve_source_names(s)
    assert set(names) == {
        "local",
        "github",
        "notion",
        "azure",
        "todoist",
        "dropbox",
        "s3",
        "gdrive",
    }
    assert len(names) == 8


def test_explicit_legacy_sqlite_backend_returns_local_only(tmp_path: Path) -> None:
    """NOTESMCP_STORAGE_BACKEND=sqlite preserves the legacy ['local'] mapping."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("NOTESMCP_")} | {
        "NOTESMCP_STORAGE_BACKEND": "sqlite"
    }
    with patch.dict(os.environ, env, clear=True):
        s = Settings(storage_backend="sqlite", sqlite_path=tmp_path / "notes.db")
        names = _resolve_source_names(s)
    assert names == ["local"]


def test_explicit_sources_env_honored(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("NOTESMCP_")} | {
        "NOTESMCP_SOURCES": "local,github"
    }
    with patch.dict(os.environ, env, clear=True):
        s = Settings(sources="local,github", sqlite_path=tmp_path / "notes.db")
        names = _resolve_source_names(s)
    assert names == ["local", "github"]


async def test_unknown_backend_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    s = Settings(sqlite_path=tmp_path / "notes.db")
    object.__setattr__(s, "storage_backend", "unknown")
    from notesmcp.core.errors import ConfigError

    with pytest.raises(ConfigError):
        await build_service(s)


@pytest.mark.parametrize("backend", ["sqlite", "github", "dropbox"])
async def test_build_adapter_opens_only_the_postgres_store(tmp_path: Path, backend: str) -> None:
    from notesmcp.core.errors import ConfigError

    s = Settings(sqlite_path=tmp_path / "notes.db")
    object.__setattr__(s, "storage_backend", backend)
    with pytest.raises(ConfigError, match="only opens storage_backend=postgres"):
        await build_adapter(s)


async def test_build_adapter_names_a_missing_postgres_url(tmp_path: Path) -> None:
    from notesmcp.core.errors import ConfigError

    s = Settings(sqlite_path=tmp_path / "notes.db")
    object.__setattr__(s, "storage_backend", "postgres")
    with pytest.raises(ConfigError, match="postgres_url is required"):
        await build_adapter(s)


@pytest.mark.skip(
    reason=(
        "PostgresAdapter is not yet wired into the aggregator UnifiedCache; "
        "storage_backend='postgres' currently maps to the 'local' source. "
        "Re-enable once a postgres-backed UnifiedCache (or a dedicated source) lands."
    ),
)
async def test_build_service_with_postgres(postgres_container) -> None:
    raw_url = postgres_container.get_connection_url()
    url = raw_url.replace("postgresql+psycopg2://", "postgresql://")
    s = Settings(storage_backend="postgres", postgres_url=url)
    svc, _ = await build_service(s)
    try:
        item = await svc.add_item(title="hi")
        assert item.title == "hi"
        assert isinstance(svc._adapter, PostgresAdapter)
    finally:
        await svc._adapter.close()


def _no_notesmcp_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)


def test_a_backend_set_in_the_env_file_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_notesmcp_env(monkeypatch, tmp_path)
    (tmp_path / ".env").write_text("NOTESMCP_STORAGE_BACKEND=sqlite\n", encoding="utf-8")
    assert _resolve_source_names(Settings()) == ["local"]


@pytest.mark.usefixtures("config_toml")
def test_a_backend_set_in_config_toml_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_notesmcp_env(monkeypatch, tmp_path)
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path))
    (tmp_path / "config.toml").write_text('storage_backend = "sqlite"\n', encoding="utf-8")
    assert _resolve_source_names(Settings()) == ["local"]


def test_sources_and_a_backend_in_the_env_file_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.core.errors import ConfigError

    _no_notesmcp_env(monkeypatch, tmp_path)
    (tmp_path / ".env").write_text(
        "NOTESMCP_SOURCES=local\nNOTESMCP_STORAGE_BACKEND=sqlite\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="conflict"):
        _resolve_source_names(Settings())
