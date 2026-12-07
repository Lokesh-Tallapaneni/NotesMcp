"""Every provider builds through ``from_context(ctx)`` from the shared Settings, left unchanged."""

from __future__ import annotations

import ast
import inspect
import os
from pathlib import Path
from typing import Any

import pytest

from notesmcp.aggregator.registry import build_provider
from notesmcp.aggregator.sync import safe_close
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.registry import lookup

SOURCES_DIR = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "sources"

_CREDS: dict[str, dict[str, str | None]] = {
    "github": {"token": "t", "login": "me", "owners": "me"},
    "notion": {"token": "t", "database_id": "d", "user_id": "u"},
    "azure": {"org": "o", "project": "p", "token": "t", "upn": "me@o"},
    "todoist": {"token": "t", "user_id": "u"},
    "dropbox": {"app_key": "k", "app_secret": "s", "refresh_token": "r", "path": None},
    "s3": {
        "bucket": "my-bucket",
        "region": "eu-west-1",
        "access_key_id": "a",
        "secret_access_key": "s",
        "key": None,
    },
    "gdrive": {"client_id": "c", "client_secret": "s", "refresh_token": "r", "file_id": "f"},
}


@pytest.fixture(autouse=True)
def _clean_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))


def _settings_calls(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == "Settings")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "Settings")
        )
    ]


def test_no_source_constructs_settings_itself() -> None:
    found = {
        f"{path.relative_to(SOURCES_DIR).as_posix()}:{line}"
        for path in sorted(SOURCES_DIR.rglob("*.py"))
        for line in _settings_calls(path)
    }
    assert not found


@pytest.mark.parametrize("name", lookup.names())
def test_every_provider_takes_only_its_context(name: str) -> None:
    cls: Any = lookup.load_source_class(name)
    assert list(inspect.signature(cls.from_context).parameters) == ["ctx"]


@pytest.mark.parametrize("name", sorted(_CREDS))
async def test_the_shared_settings_reach_the_source_and_stay_unchanged(
    tmp_path: Path, name: str
) -> None:
    family = lookup.family(name)
    shared = Settings(**{f"{family}_request_timeout": 7.5})
    before = shared.model_dump()
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    try:
        cls: Any = lookup.load_source_class(name)
        source: Any = await build_provider(
            name, cls, cache=cache, settings=shared, creds=_CREDS[name]
        )
        assert shared.model_dump() == before
        if family == "blob":
            assert source._blob._timeout.read == 7.5
        else:
            assert source._settings.request_timeout == 7.5
        await safe_close(source)
    finally:
        await cache.close()


@pytest.mark.parametrize(
    ("name", "attribute", "key"),
    [
        ("github", "_token", "token"),
        ("github", "_owners_raw", "owners"),
        ("notion", "_database_id", "database_id"),
        ("azure", "_upn", "upn"),
        ("todoist", "_user_id", "user_id"),
    ],
)
async def test_credentials_reach_the_source(
    tmp_path: Path, name: str, attribute: str, key: str
) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    try:
        cls: Any = lookup.load_source_class(name)
        source: Any = await build_provider(
            name, cls, cache=cache, settings=Settings(), creds=_CREDS[name]
        )
        assert getattr(source, attribute) == _CREDS[name][key]
        await safe_close(source)
    finally:
        await cache.close()
