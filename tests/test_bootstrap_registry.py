"""Source-name resolution reads the provider registry; results equal the hand lists it replaced."""

from __future__ import annotations

import ast
import itertools
import os
from pathlib import Path

import pytest

from notesmcp import bootstrap
from notesmcp.bootstrap import resolve_source_names
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError

BOOTSTRAP = Path(bootstrap.__file__)
_ALL = ("local", "github", "notion", "azure", "todoist", "dropbox", "s3", "gdrive")


def _expected(sources: str | None) -> list[str] | type[ConfigError]:
    """Every registered source when unset; the listed ones otherwise ('blob' is not a source)."""
    if not sources:
        return list(_ALL)
    names = [s.strip() for s in sources.split(",") if s.strip()]
    return ConfigError if "blob" in names else names


@pytest.fixture(autouse=True)
def _clean_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))


def _resolve(sources: str | None) -> list[str] | type[ConfigError]:
    settings = Settings(sources=sources) if sources is not None else Settings()
    try:
        return resolve_source_names(settings)
    except ConfigError:
        return ConfigError


_SOURCE_LISTS = [
    None,
    *(
        ",".join(combo)
        for size in (1, 2)
        for combo in itertools.permutations([*_ALL, "blob"], size)
    ),
    ",".join(_ALL),
    " local , github ,",
    "blob,local",
]


@pytest.mark.parametrize("sources", _SOURCE_LISTS)
def test_every_sources_list_resolves_from_the_registry(sources: str | None) -> None:
    assert _resolve(sources) == _expected(sources)


def test_blob_in_sources_names_the_stores_to_use_instead() -> None:
    with pytest.raises(ConfigError, match=r"'blob'.*dropbox, s3, gdrive"):
        resolve_source_names(Settings(sources="local,blob"))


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
