import httpx
import pytest
import respx

from notesmcp.core.errors import AdapterError
from notesmcp.sources.notion.client import NotionClient

_DB = "db123"
_PROBE = f"/v1/databases/{_DB}"


async def test_query_database_raises_on_has_more_true_with_null_cursor() -> None:
    page1 = httpx.Response(
        200,
        json={"results": [{"id": "p1"}], "has_more": True, "next_cursor": None},
    )
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.post(f"/v1/databases/{_DB}/query", name="query").mock(side_effect=[page1])
        c = NotionClient(token="secret", database_id=_DB)
        await c.open()
        with pytest.raises(AdapterError, match="has_more=true but next_cursor=null"):
            await c.query_database(_DB)
        await c.close()


async def test_a_query_whose_next_page_repeats_stops_instead_of_looping() -> None:
    again = httpx.Response(
        200, json={"results": [{"id": "p1"}], "has_more": True, "next_cursor": "c1"}
    )
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.post(f"/v1/databases/{_DB}/query", name="query").mock(return_value=again)
        c = NotionClient(token="secret", database_id=_DB)
        await c.open()
        with pytest.raises(AdapterError, match="the next page repeats"):
            await c.query_database(_DB)
        await c.close()
