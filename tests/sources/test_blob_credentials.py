"""Tests for BlobSource credential schemas + from_credentials classmethods."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.credentials.errors import CredentialValidationError
from notesmcp.sources.blob import (
    DROPBOX_CREDENTIAL_SCHEMA,
    GDRIVE_CREDENTIAL_SCHEMA,
    S3_CREDENTIAL_SCHEMA,
    BlobSource,
)


def test_dropbox_schema() -> None:
    assert DROPBOX_CREDENTIAL_SCHEMA.source == "dropbox"
    assert [f.key for f in DROPBOX_CREDENTIAL_SCHEMA.fields] == ["token", "path"]


def test_s3_schema() -> None:
    assert S3_CREDENTIAL_SCHEMA.source == "s3"
    keys = [f.key for f in S3_CREDENTIAL_SCHEMA.fields]
    assert keys == ["bucket", "region", "access_key_id", "secret_access_key", "key"]


def test_gdrive_schema() -> None:
    assert GDRIVE_CREDENTIAL_SCHEMA.source == "gdrive"
    keys = [f.key for f in GDRIVE_CREDENTIAL_SCHEMA.fields]
    assert keys == ["token", "file_id"]


async def test_dropbox_from_credentials(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = await BlobSource.from_credentials_dropbox(
            cache=cache, creds={"token": "x", "path": "/note.json"}
        )
        assert src.name == "dropbox"
    finally:
        await cache.close()


async def test_s3_missing_required(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(CredentialValidationError) as ei:
            await BlobSource.from_credentials_s3(
                cache=cache,
                creds={
                    "bucket": "b",
                    "region": None,
                    "access_key_id": "k",
                    "secret_access_key": "s",
                    "key": None,
                },
            )
        assert ei.value.field == "region"
    finally:
        await cache.close()


async def test_gdrive_from_credentials(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = await BlobSource.from_credentials_gdrive(
            cache=cache, creds={"token": "refresh_t", "file_id": "fid"}
        )
        assert src.name == "gdrive"
    finally:
        await cache.close()
