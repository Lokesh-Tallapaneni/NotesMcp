"""Tests for the _BlobStore registry and BlobAdapter.for_store factory."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.adapters.blob import BlobAdapter
from notesmcp.adapters.blob._registry import _STORE_REGISTRY
from notesmcp.core.errors import ConfigError


def test_registry_contains_three_known_stores() -> None:
    assert set(_STORE_REGISTRY) == {"dropbox", "s3", "gdrive"}


@pytest.mark.parametrize(
    ("name", "kwargs"),
    [
        ("dropbox", {"app_key": "k", "app_secret": "s", "refresh_token": "r", "path": "/x.json"}),
        (
            "s3",
            {
                "bucket": "b",
                "key": "k.json",
                "region": "us-east-1",
                "access_key_id": "a",
                "secret_access_key": "s",
            },
        ),
        ("gdrive", {"client_id": "c", "client_secret": "s", "refresh_token": "r", "file_id": "f"}),
    ],
)
def test_for_store_builds_adapter_with_matching_store(
    tmp_path: Path, name: str, kwargs: dict[str, str]
) -> None:
    ad = BlobAdapter.for_store(name, cache_path=tmp_path / "b.db", **kwargs)
    assert isinstance(ad, BlobAdapter)
    assert ad._store.name == name


def test_for_store_unknown_name_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown blob store"):
        BlobAdapter.for_store("unknown", cache_path=tmp_path / "b.db")
