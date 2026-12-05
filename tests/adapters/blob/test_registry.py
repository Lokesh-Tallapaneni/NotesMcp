"""Tests for the _BlobStore registry."""

from __future__ import annotations

from notesmcp.adapters.blob._registry import _STORE_REGISTRY


def test_registry_contains_three_known_stores() -> None:
    assert set(_STORE_REGISTRY) == {"dropbox", "s3", "gdrive"}
