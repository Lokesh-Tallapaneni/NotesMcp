from __future__ import annotations

import pytest

from notesmcp.adapters.todoist import TodoistAdapter

pytestmark = pytest.mark.asyncio


async def test_todoist_backend_info_shape(adapter: TodoistAdapter) -> None:
    info = await adapter.backend_info()
    assert info["backend"] == "todoist"
    assert info["is_remote"] is True
    assert isinstance(info["identity"], dict)
