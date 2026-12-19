import httpx
import pytest
import respx

from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.sources.notion.client import NotionClient

_DB = "db123"
_PROBE = f"/v1/databases/{_DB}"


async def test_open_close_auth_probe_ok() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(
            return_value=httpx.Response(200, json={"object": "database"})
        )
        c = NotionClient(token="secret", database_id=_DB)
        await c.open()
        await c.close()
        assert mock["probe"].called


async def test_auth_probe_401_raises_config_error() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE).mock(return_value=httpx.Response(401, json={}))
        c = NotionClient(token="bad", database_id=_DB)
        with pytest.raises(ConfigError, match="notion auth failed"):
            await c.open()


async def test_auth_probe_404_raises_config_error() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE).mock(return_value=httpx.Response(404, json={}))
        c = NotionClient(token="secret", database_id=_DB)
        with pytest.raises(ConfigError, match="not found or not shared"):
            await c.open()


async def test_auth_probe_5xx_raises_adapter_error() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE).mock(return_value=httpx.Response(503, json={}))
        c = NotionClient(token="secret", database_id=_DB)
        with pytest.raises(AdapterError, match="upstream error: 503"):
            await c.open()


async def test_post_succeeds() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.post("/v1/pages", name="create_page").mock(
            return_value=httpx.Response(200, json={"id": "page-abc"})
        )
        c = NotionClient(token="secret", database_id=_DB)
        await c.open()
        resp = await c.post("/v1/pages", json={"parent": {"database_id": _DB}})
        assert resp.status_code == 200
        assert resp.json()["id"] == "page-abc"
        assert mock["create_page"].called
        await c.close()


async def test_request_5xx_raises() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.post("/v1/pages", name="bad").mock(return_value=httpx.Response(503, json={}))
        c = NotionClient(token="secret", database_id=_DB)
        await c.open()
        with pytest.raises(AdapterError, match="upstream error: 503"):
            await c.post("/v1/pages", json={})
        await c.close()


async def test_request_429_raises() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.post("/v1/pages", name="rate").mock(
            return_value=httpx.Response(429, json={}, headers={"Retry-After": "10"})
        )
        c = NotionClient(token="secret", database_id=_DB)
        await c.open()
        with pytest.raises(AdapterError, match="rate limit"):
            await c.post("/v1/pages", json={})
        await c.close()


async def test_request_connection_error_raises() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.post("/v1/pages", name="connerr").mock(side_effect=httpx.ConnectError("refused"))
        c = NotionClient(token="secret", database_id=_DB)
        await c.open()
        with pytest.raises(AdapterError, match="cannot reach Notion"):
            await c.post("/v1/pages", json={})
        await c.close()


async def test_query_database_single_page() -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get(_PROBE, name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.post(f"/v1/databases/{_DB}/query", name="query").mock(
            return_value=httpx.Response(
                200,
                json={"results": [{"id": "p1"}], "has_more": False},
            )
        )
        c = NotionClient(token="secret", database_id=_DB)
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
        mock.get(_PROBE, name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.post(f"/v1/databases/{_DB}/query", name="query").mock(side_effect=[page1, page2])
        c = NotionClient(token="secret", database_id=_DB)
        await c.open()
        results = await c.query_database(_DB)
        assert [r["id"] for r in results] == ["p1", "p2"]
        await c.close()


def test_a_retry_after_reset_is_anchored_when_the_answer_arrives() -> None:
    from datetime import UTC, datetime, timedelta

    now = [datetime(2026, 12, 6, 12, 0, tzinfo=UTC)]
    client = NotionClient(token="t", database_id="d")
    client._clock = lambda: now[0]
    client._pause_until_retry_after(httpx.Response(429, headers={"Retry-After": "30"}))
    reset = datetime(2026, 12, 6, 12, 0, 30, tzinfo=UTC)
    assert client.ratelimit_reset_wallclock == reset
    # Reading the status later must not push the reset further out.
    now[0] += timedelta(seconds=20)
    assert client.ratelimit_reset_wallclock == reset
