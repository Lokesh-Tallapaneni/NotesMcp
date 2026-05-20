import httpx
import pytest
import respx

from notesmcp.adapters.notion.client import _NotionClient
from notesmcp.core.errors import AdapterError, ConfigError

_DB = "db123"
_PROBE = f"/v1/databases/{_DB}"


async def test_open_close_auth_probe_ok() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(
            return_value=httpx.Response(200, json={"object": "database"})
        )
        c = _NotionClient(token="secret", database_id=_DB)
        await c.open()
        await c.close()
        assert mock["probe"].called


async def test_auth_probe_401_raises_config_error() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE).mock(return_value=httpx.Response(401, json={}))
        c = _NotionClient(token="bad", database_id=_DB)
        with pytest.raises(ConfigError, match="notion auth failed"):
            await c.open()


async def test_auth_probe_404_raises_config_error() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE).mock(return_value=httpx.Response(404, json={}))
        c = _NotionClient(token="secret", database_id=_DB)
        with pytest.raises(ConfigError, match="not found or not shared"):
            await c.open()


async def test_auth_probe_5xx_raises_adapter_error() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE).mock(return_value=httpx.Response(503, json={}))
        c = _NotionClient(token="secret", database_id=_DB)
        with pytest.raises(AdapterError, match="upstream error: 503"):
            await c.open()


async def test_post_succeeds() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(
            return_value=httpx.Response(200, json={})
        )
        mock.post("/v1/pages", name="create_page").mock(
            return_value=httpx.Response(200, json={"id": "page-abc"})
        )
        c = _NotionClient(token="secret", database_id=_DB)
        await c.open()
        resp = await c.post("/v1/pages", json={"parent": {"database_id": _DB}})
        assert resp.status_code == 200
        assert resp.json()["id"] == "page-abc"
        assert mock["create_page"].called
        await c.close()


async def test_request_5xx_raises() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(
            return_value=httpx.Response(200, json={})
        )
        mock.post("/v1/pages", name="bad").mock(
            return_value=httpx.Response(503, json={})
        )
        c = _NotionClient(token="secret", database_id=_DB)
        await c.open()
        with pytest.raises(AdapterError, match="upstream error: 503"):
            await c.post("/v1/pages", json={})
        await c.close()


async def test_request_429_raises() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(
            return_value=httpx.Response(200, json={})
        )
        mock.post("/v1/pages", name="rate").mock(
            return_value=httpx.Response(429, json={}, headers={"Retry-After": "10"})
        )
        c = _NotionClient(token="secret", database_id=_DB)
        await c.open()
        with pytest.raises(AdapterError, match="rate limit"):
            await c.post("/v1/pages", json={})
        await c.close()


async def test_request_connection_error_raises() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(
            return_value=httpx.Response(200, json={})
        )
        mock.post("/v1/pages", name="connerr").mock(
            side_effect=httpx.ConnectError("refused")
        )
        c = _NotionClient(token="secret", database_id=_DB)
        await c.open()
        with pytest.raises(AdapterError, match="cannot reach Notion"):
            await c.post("/v1/pages", json={})
        await c.close()


async def test_query_database_single_page() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(
            return_value=httpx.Response(200, json={})
        )
        mock.post(f"/v1/databases/{_DB}/query", name="query").mock(
            return_value=httpx.Response(
                200,
                json={"results": [{"id": "p1"}], "has_more": False},
            )
        )
        c = _NotionClient(token="secret", database_id=_DB)
        await c.open()
        results = await c.query_database(_DB)
        assert results == [{"id": "p1"}]
        await c.close()


async def test_query_database_paginates() -> None:
    page1 = httpx.Response(
        200,
        json={"results": [{"id": "p1"}], "has_more": True, "next_cursor": "c2"},
    )
    page2 = httpx.Response(
        200,
        json={"results": [{"id": "p2"}], "has_more": False},
    )
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(
            return_value=httpx.Response(200, json={})
        )
        mock.post(f"/v1/databases/{_DB}/query", name="query").mock(
            side_effect=[page1, page2]
        )
        c = _NotionClient(token="secret", database_id=_DB)
        await c.open()
        results = await c.query_database(_DB)
        assert [r["id"] for r in results] == ["p1", "p2"]
        await c.close()
