from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import CredentialValidationError
from notesmcp.sources.notion.source import NotionSource
from tests.providers._context import source_context


def test_notion_schema_fields() -> None:
    schema = NotionSource.CREDENTIAL_SCHEMA
    assert schema.source == "notion"
    keys = [f.key for f in schema.fields]
    assert keys == ["token", "database_id", "user_id"]
    assert schema.field("token").kind == "secret"


async def test_notion_from_credentials_happy(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        src = await NotionSource.from_context(
            source_context(
                cache,
                "notion",
                Settings(),
                creds={"token": "secret_t", "database_id": "db123", "user_id": "u456"},
            )
        )
        assert src.name == "notion"
    finally:
        await cache.close()


async def test_notion_from_credentials_missing_required(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(CredentialValidationError) as ei:
            await NotionSource.from_context(
                source_context(
                    cache,
                    "notion",
                    Settings(),
                    creds={"token": "t", "database_id": None, "user_id": "u"},
                )
            )
        assert ei.value.field == "database_id"
    finally:
        await cache.close()
