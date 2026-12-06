"""The blob backends' credential schemas and how each builds from its context."""

from __future__ import annotations

from pathlib import Path

import pytest
import respx
from httpx import Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import CredentialValidationError
from notesmcp.sources.blob.source import (
    DROPBOX_CREDENTIAL_SCHEMA,
    GDRIVE_CREDENTIAL_SCHEMA,
    S3_CREDENTIAL_SCHEMA,
    DropboxSource,
    GDriveSource,
    S3Source,
)
from tests.providers._context import source_context


def test_dropbox_schema() -> None:
    assert DROPBOX_CREDENTIAL_SCHEMA.source == "dropbox"
    assert [f.key for f in DROPBOX_CREDENTIAL_SCHEMA.fields] == [
        "app_key",
        "app_secret",
        "refresh_token",
        "path",
    ]
    assert [f.key for f in DROPBOX_CREDENTIAL_SCHEMA.required_fields()] == [
        "app_key",
        "app_secret",
        "refresh_token",
    ]


def test_s3_schema() -> None:
    assert S3_CREDENTIAL_SCHEMA.source == "s3"
    keys = [f.key for f in S3_CREDENTIAL_SCHEMA.fields]
    assert keys == [
        "bucket",
        "region",
        "access_key_id",
        "secret_access_key",
        "key",
        "session_token",
    ]


def test_gdrive_schema() -> None:
    assert GDRIVE_CREDENTIAL_SCHEMA.source == "gdrive"
    keys = [f.key for f in GDRIVE_CREDENTIAL_SCHEMA.fields]
    assert keys == ["client_id", "client_secret", "refresh_token", "file_id"]


async def test_dropbox_from_context(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = await DropboxSource.from_context(
            source_context(
                cache,
                "dropbox",
                Settings(),
                creds={
                    "app_key": "k",
                    "app_secret": "s",
                    "refresh_token": "r",
                    "path": "/note.json",
                },
            )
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
            await S3Source.from_context(
                source_context(
                    cache,
                    "s3",
                    Settings(),
                    creds={
                        "bucket": "b",
                        "region": None,
                        "access_key_id": "k",
                        "secret_access_key": "s",
                        "key": None,
                    },
                )
            )
        assert ei.value.field == "region"
    finally:
        await cache.close()


async def test_gdrive_from_context(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = await GDriveSource.from_context(
            source_context(
                cache,
                "gdrive",
                Settings(),
                creds={
                    "client_id": "c",
                    "client_secret": "s",
                    "refresh_token": "refresh_t",
                    "file_id": "fid",
                },
            )
        )
        assert src.name == "gdrive"
    finally:
        await cache.close()


async def test_dropbox_without_an_app_secret_is_rejected(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(CredentialValidationError) as ei:
            await DropboxSource.from_context(
                source_context(
                    cache,
                    "dropbox",
                    Settings(),
                    creds={"app_key": "k", "app_secret": None, "refresh_token": "r", "path": None},
                )
            )
        assert ei.value.field == "app_secret"
    finally:
        await cache.close()


@respx.mock
async def test_dropbox_sync_with_a_revoked_refresh_token_records_the_cause(
    tmp_path: Path,
) -> None:
    respx.post("https://api.dropboxapi.com/oauth2/token").mock(
        return_value=Response(400, json={"error": "invalid_grant"})
    )
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = await DropboxSource.from_context(
            source_context(
                cache,
                "dropbox",
                Settings(),
                creds={"app_key": "k", "app_secret": "s", "refresh_token": "r", "path": None},
            )
        )
        result = await src.sync(since=None, identity=None)
        status = await src.sync_status()
        health = await src.health_check()
    finally:
        await cache.close()
    assert result.outcome == "failed"
    assert "refresh token is revoked or expired" in (status.last_error or "")
    assert health.healthy is False
    assert health.exc_class == "ConfigError"


@respx.mock
async def test_dropbox_connect_check_exchanges_the_token_and_probes(tmp_path: Path) -> None:
    token = respx.post("https://api.dropboxapi.com/oauth2/token").mock(
        return_value=Response(200, json={"access_token": "a", "expires_in": 14400})
    )
    respx.post("https://api.dropboxapi.com/2/users/get_current_account").mock(
        return_value=Response(200, json={})
    )
    respx.post("https://api.dropboxapi.com/2/files/get_metadata").mock(
        return_value=Response(409, json={"error_summary": "path/not_found/"})
    )
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = await DropboxSource.from_context(
            source_context(
                cache,
                "dropbox",
                Settings(),
                creds={"app_key": "k", "app_secret": "s", "refresh_token": "r", "path": None},
            )
        )
        health = await src.health_check()
    finally:
        await cache.close()
    assert health.healthy is True
    assert token.call_count == 1
