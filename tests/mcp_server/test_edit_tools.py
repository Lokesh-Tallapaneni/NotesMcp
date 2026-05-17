import pytest
import pytest_asyncio

from notesmcp.core.services import ItemService
from notesmcp.mcp_server.tools import ToolError, Tools, build_tools
from tests.core.fake_adapter import FakeAdapter


@pytest_asyncio.fixture
async def tools() -> Tools:
    return build_tools(ItemService(adapter=FakeAdapter()))


async def test_update_item(tools: Tools) -> None:
    created = await tools.add_item(title="orig")
    updated = await tools.update_item(item_id=created["id"], title="new")
    assert updated["title"] == "new"


async def test_set_body(tools: Tools) -> None:
    created = await tools.add_item(title="t")
    updated = await tools.set_body(item_id=created["id"], body="new body")
    assert updated["body"] == "new body"


async def test_archive_item(tools: Tools) -> None:
    created = await tools.add_item(title="t")
    result = await tools.archive_item(item_id=created["id"])
    assert result == {"ok": True}


async def test_archive_missing_maps_not_found(tools: Tools) -> None:
    with pytest.raises(ToolError) as ctx:
        await tools.archive_item(item_id="01" + "Z" * 24)
    assert ctx.value.code == "not_found"
