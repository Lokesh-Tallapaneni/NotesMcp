"""Source-name resolution reads the provider registry; results equal the hand lists it replaced."""

from __future__ import annotations

import ast
import itertools
import os
import typing
from pathlib import Path

import pytest

from notesmcp import bootstrap
from notesmcp.bootstrap import _resolve_source_names
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError

BOOTSTRAP = Path(bootstrap.__file__)
BACKENDS: tuple[str, ...] = typing.get_args(Settings.model_fields["storage_backend"].annotation)
_ALL = ("local", "github", "notion", "azure", "todoist", "dropbox", "s3", "gdrive")
_BLOB = {"dropbox": "dropbox", "s3": "s3", "gdrive": "gdrive"}


def _expected(sources: str | None, backend: str | None) -> list[str] | type[ConfigError]:
    """The resolution before the registry, copied from bootstrap.py at a3d0cffa."""
    effective = backend or "sqlite"

    def rewrite(name: str) -> str | None:
        if name != "blob":
            return name
        return _BLOB.get(effective)

    if sources:
        if backend is not None:
            return ConfigError
        out = [rewrite(s.strip()) for s in sources.split(",") if s.strip()]
        if any(n is None for n in out):
            return ConfigError
        return [n for n in out if n is not None]
    if effective in {"sqlite", "postgres"}:
        return list(_ALL) if backend is None else ["local"]
    if effective in _BLOB:
        return [_BLOB[effective]]
    return [effective]


@pytest.fixture(autouse=True)
def _clean_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))


def _resolve(sources: str | None, backend: str | None) -> list[str] | type[ConfigError]:
    kwargs: dict[str, typing.Any] = {}
    if sources is not None:
        kwargs["sources"] = sources
    if backend is not None:
        kwargs["storage_backend"] = backend
    settings = Settings.model_construct(**kwargs) if backend else Settings(**kwargs)
    try:
        return _resolve_source_names(settings)
    except ConfigError:
        return ConfigError


@pytest.mark.parametrize("backend", [None, *BACKENDS])
def test_every_storage_backend_resolves_as_before(backend: str | None) -> None:
    assert _resolve(None, backend) == _expected(None, backend)


_SOURCE_LISTS = [
    ",".join(combo) for size in (1, 2) for combo in itertools.permutations([*_ALL, "blob"], size)
] + [",".join(_ALL), " local , github ,", "blob,local"]


@pytest.mark.parametrize("sources", _SOURCE_LISTS)
@pytest.mark.parametrize("backend", [None, "sqlite", "s3"])
def test_every_sources_list_resolves_as_before(sources: str, backend: str | None) -> None:
    assert _resolve(sources, backend) == _expected(sources, backend)


def test_bootstrap_names_no_provider() -> None:
    tree = ast.parse(BOOTSTRAP.read_text(encoding="utf-8"))
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    names |= {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    assert not names & {"SourceName", "ALL_SOURCE_NAMES"}
    literals = {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    assert not literals & set(_ALL)
