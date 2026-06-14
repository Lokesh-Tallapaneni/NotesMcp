from __future__ import annotations

import pytest

from notesmcp.adapters.notion import NotionAdapter

pytestmark = pytest.mark.asyncio


async def test_notion_backend_info_shape(adapter: NotionAdapter) -> None:
    info = await adapter.backend_info()
    assert info["backend"] == "notion"
    assert info["is_remote"] is True
    assert info["identity"].get("database_id")
    assert "secret_" not in " ".join(info["identity"].values())
