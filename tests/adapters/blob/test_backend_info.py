"""Tests for BlobAdapter.backend_info() across all three store types."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.adapters.blob.base import BlobAdapter
from notesmcp.adapters.blob.dropbox_store import _DropboxStore
from notesmcp.adapters.blob.gdrive_store import _GoogleDriveStore
from notesmcp.adapters.blob.s3_store import _S3Store
from tests.adapters.blob.fake_store import FakeBlobStore

pytestmark = pytest.mark.asyncio


async def test_fake_store_backend_info(tmp_path: Path) -> None:
    store = FakeBlobStore()
    ad = BlobAdapter(store=store, cache_path=tmp_path / "blob.db")
    await ad.open()
    try:
        info = await ad.backend_info()
    finally:
        await ad.close()
    assert info["backend"] == "fake"
    assert info["is_remote"] is True
    assert isinstance(info["identity"], dict)


async def test_dropbox_backend_info(tmp_path: Path) -> None:
    store = _DropboxStore(
        app_key="k", app_secret="s", refresh_token="sl.test-token", path="/notes/data.json"
    )
    ad = BlobAdapter(store=store, cache_path=tmp_path / "blob.db")
    info = await ad.backend_info()
    assert info["backend"] == "dropbox"
    assert info["is_remote"] is True
    assert info["identity"]["path"] == "/notes/data.json"
    flat = " ".join(info["identity"].values())
    assert "sl." not in flat and "Bearer" not in flat


async def test_s3_backend_info(tmp_path: Path) -> None:
    store = _S3Store(
        bucket="mybucket",
        key="notes/data.json",
        region="us-east-1",
        access_key_id="AKIAIOSFODNN7EXAMPLE",
        secret_access_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    )
    ad = BlobAdapter(store=store, cache_path=tmp_path / "blob.db")
    info = await ad.backend_info()
    assert info["backend"] == "s3"
    assert info["is_remote"] is True
    assert info["identity"]["bucket"] == "mybucket"
    assert info["identity"]["key"] == "notes/data.json"
    assert info["identity"]["region"] == "us-east-1"
    flat = " ".join(info["identity"].values())
    assert "AKIA" not in flat and "wJalr" not in flat


async def test_gdrive_backend_info(tmp_path: Path) -> None:
    _FILE_ID = "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms"
    store = _GoogleDriveStore(
        client_id="c", client_secret="s", refresh_token="ya29.test-token", file_id=_FILE_ID
    )
    ad = BlobAdapter(store=store, cache_path=tmp_path / "blob.db")
    info = await ad.backend_info()
    assert info["backend"] == "gdrive"
    assert info["is_remote"] is True
    assert info["identity"].get("file_id") == _FILE_ID
    flat = " ".join(info["identity"].values())
    assert "ya29" not in flat and "Bearer" not in flat
