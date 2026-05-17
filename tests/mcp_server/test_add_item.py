import pytest

from notesmcp.core.services import ItemService
from notesmcp.mcp_server.tools import ToolError, build_tools
from tests.core.fake_adapter import FakeAdapter


def _service() -> ItemService:
    return ItemService(adapter=FakeAdapter())


async def test_add_item_tool_creates_and_returns() -> None:
    svc = _service()
    tools = build_tools(svc)
    out = await tools.add_item(title="x")
    assert out["title"] == "x"
    assert "id" in out
    assert out["is_task"] is False


async def test_add_item_tool_with_is_task() -> None:
    svc = _service()
    tools = build_tools(svc)
    out = await tools.add_item(title="t", is_task=True)
    assert out["is_task"] is True


async def test_add_item_tool_validation_error_maps_to_code() -> None:
    svc = _service()
    tools = build_tools(svc)
    with pytest.raises(ToolError) as ctx:
        await tools.add_item(title="x" * 500)
    assert ctx.value.code == "validation"
