from __future__ import annotations

import pytest

from notesmcp.adapters.azure import AzureDevOpsAdapter

pytestmark = pytest.mark.asyncio


async def test_azure_backend_info_shape(adapter: AzureDevOpsAdapter) -> None:
    info = await adapter.backend_info()
    assert info["backend"] == "azure"
    assert info["is_remote"] is True
    assert info["identity"]["org"]
    assert info["identity"]["project"]
