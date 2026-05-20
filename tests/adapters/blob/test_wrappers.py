"""Tests for the three blob adapter wrapper classes."""

from __future__ import annotations

from pathlib import Path

from notesmcp.adapters.blob import (
    BlobAdapter,
    DropboxAdapter,
    GoogleDriveAdapter,
    S3Adapter,
)


def test_dropbox_adapter_is_blob_adapter(tmp_path: Path) -> None:
    ad = DropboxAdapter(
        token="t", path="/x.json", cache_path=tmp_path / "b.db"
    )
    assert isinstance(ad, BlobAdapter)


def test_s3_adapter_is_blob_adapter(tmp_path: Path) -> None:
    ad = S3Adapter(
        bucket="b", key="k.json", region="us-east-1",
        access_key_id="a", secret_access_key="s",
        cache_path=tmp_path / "b.db",
    )
    assert isinstance(ad, BlobAdapter)


def test_gdrive_adapter_is_blob_adapter(tmp_path: Path) -> None:
    ad = GoogleDriveAdapter(
        token="t", file_id="f", cache_path=tmp_path / "b.db"
    )
    assert isinstance(ad, BlobAdapter)
