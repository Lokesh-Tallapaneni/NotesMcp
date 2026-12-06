from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import CredentialValidationError
from notesmcp.sources.azure.source import AzureSource
from tests.providers._context import source_context


def test_azure_schema_fields() -> None:
    schema = AzureSource.CREDENTIAL_SCHEMA
    assert schema.source == "azure"
    keys = [f.key for f in schema.fields]
    assert keys == ["org", "project", "token", "upn"]
    assert schema.field("token").kind == "secret"


@pytest.mark.asyncio
async def test_azure_from_credentials_happy(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = await AzureSource.from_context(
            source_context(
                cache,
                "azure",
                Settings(),
                creds={
                    "org": "contoso",
                    "project": "platform",
                    "token": "pat",
                    "upn": "me@contoso.com",
                },
            )
        )
        assert src.name == "azure"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_azure_from_credentials_missing_required(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(CredentialValidationError) as ei:
            await AzureSource.from_context(
                source_context(
                    cache,
                    "azure",
                    Settings(),
                    creds={"org": "o", "project": None, "token": "t", "upn": "u@o"},
                )
            )
        assert ei.value.field == "project"
    finally:
        await cache.close()
