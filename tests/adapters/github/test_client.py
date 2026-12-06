import httpx
import pytest
import respx

from notesmcp.adapters.github.client import _GitHubClient
from notesmcp.core.errors import AdapterError, ConfigError


async def test_open_does_auth_probe_against_repo() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r", name="GET /repos/o/r").mock(
            return_value=httpx.Response(200, json={"name": "r"})
        )
        c = _GitHubClient(token="ghp_test", owner="o", repo="r")
        await c.open()
        await c.close()
        route = mock["GET /repos/o/r"]  # type: ignore[index]
        assert route.called


async def test_open_with_bad_token_raises_config_error() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r").mock(
            return_value=httpx.Response(401, json={"message": "Bad credentials"})
        )
        c = _GitHubClient(token="ghp_bad", owner="o", repo="r")
        with pytest.raises(ConfigError, match="github auth failed"):
            await c.open()


async def test_a_refused_probe_keeps_the_upstream_body_and_repo_out_of_the_message() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/acme/secret-repo").mock(
            return_value=httpx.Response(401, json={"message": "token ghp_xyz revoked by acme-sso"})
        )
        c = _GitHubClient(token="ghp_bad", owner="acme", repo="secret-repo")
        with pytest.raises(ConfigError) as refused:
            await c.open()
    assert "acme" not in str(refused.value) and "ghp_xyz" not in str(refused.value)


async def test_a_missing_repo_message_does_not_name_the_owner_or_repo() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/acme/secret-repo").mock(return_value=httpx.Response(404, json={}))
        c = _GitHubClient(token="ghp_test", owner="acme", repo="secret-repo")
        with pytest.raises(ConfigError) as refused:
            await c.open()
    assert "acme" not in str(refused.value) and "secret-repo" not in str(refused.value)


async def test_open_with_unknown_repo_raises_config_error() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r").mock(return_value=httpx.Response(404, json={"message": "Not Found"}))
        c = _GitHubClient(token="ghp_test", owner="o", repo="r")
        with pytest.raises(ConfigError, match=r"repository not found"):
            await c.open()


async def test_rate_limit_remaining_recorded_from_probe() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r").mock(
            return_value=httpx.Response(
                200,
                json={},
                headers={"X-RateLimit-Remaining": "4999", "X-RateLimit-Reset": "1700000000"},
            )
        )
        c = _GitHubClient(token="ghp_test", owner="o", repo="r")
        await c.open()
        assert c.ratelimit_remaining == 4999
        assert c.ratelimit_resets_at is not None
        await c.close()


async def test_get_request_sends_auth_header() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r", name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.get("/repos/o/r/issues/1", name="get_issue").mock(
            return_value=httpx.Response(200, json={"number": 1})
        )
        c = _GitHubClient(token="ghp_x", owner="o", repo="r")
        await c.open()
        await c.get("/repos/o/r/issues/1")
        req = mock["get_issue"].calls.last.request
        assert req.headers["Authorization"] == "Bearer ghp_x"
        assert req.headers["X-GitHub-Api-Version"] == "2022-11-28"
        await c.close()


async def test_5xx_raises_adapter_error() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r", name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.get("/repos/o/r/issues/1", name="bad").mock(
            return_value=httpx.Response(502, json={"message": "Bad Gateway"})
        )
        c = _GitHubClient(token="ghp_x", owner="o", repo="r")
        await c.open()
        with pytest.raises(AdapterError, match="upstream error: 502"):
            await c.get("/repos/o/r/issues/1")
        await c.close()


async def test_rate_limit_zero_refuses_call() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r", name="probe").mock(
            return_value=httpx.Response(
                200,
                json={},
                headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "4102444800"},
            )
        )
        c = _GitHubClient(token="ghp_x", owner="o", repo="r")
        await c.open()
        with pytest.raises(AdapterError, match="rate limit exhausted"):
            await c.get("/repos/o/r/issues/1")
        await c.close()


async def test_connection_error_raises_adapter_error() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r", name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.get("/repos/o/r/issues/1", name="connerr").mock(side_effect=httpx.ConnectError("boom"))
        c = _GitHubClient(token="ghp_x", owner="o", repo="r")
        await c.open()
        with pytest.raises(AdapterError, match="cannot reach GitHub"):
            await c.get("/repos/o/r/issues/1")
        await c.close()


async def test_429_raises_adapter_error() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r", name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.get("/repos/o/r/issues/1", name="rate").mock(
            return_value=httpx.Response(429, json={"message": "Rate limited"})
        )
        c = _GitHubClient(token="ghp_x", owner="o", repo="r")
        await c.open()
        with pytest.raises(AdapterError, match="rate limit \\(429\\)"):
            await c.get("/repos/o/r/issues/1")
        await c.close()


async def test_get_paginated_follows_link_header() -> None:
    page1 = [{"number": 1}, {"number": 2}]
    page2 = [{"number": 3}]
    _call_count = 0

    def _issues_side_effect(request: httpx.Request) -> httpx.Response:
        nonlocal _call_count
        _call_count += 1
        if _call_count == 1:
            return httpx.Response(
                200,
                json=page1,
                headers={
                    "Link": (
                        '<https://api.github.com/repos/o/r/issues?page=2&per_page=100>; rel="next"'
                    ),
                },
            )
        return httpx.Response(200, json=page2)

    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r", name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.get("/repos/o/r/issues", name="issues").mock(side_effect=_issues_side_effect)
        c = _GitHubClient(token="ghp_x", owner="o", repo="r")
        await c.open()
        items = await c.get_paginated("/repos/o/r/issues")
        assert [i["number"] for i in items] == [1, 2, 3]
        await c.close()


async def test_get_with_etag_returns_304_when_unchanged() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r", name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.get("/repos/o/r/issues/1", name="cond").mock(return_value=httpx.Response(304))
        c = _GitHubClient(token="ghp_x", owner="o", repo="r")
        await c.open()
        status, new_etag, body = await c.get_with_etag("/repos/o/r/issues/1", etag='W/"abc"')
        assert status == 304
        assert new_etag == 'W/"abc"'
        assert body is None
        req = mock["cond"].calls.last.request
        assert req.headers["If-None-Match"] == 'W/"abc"'
        await c.close()


async def test_get_with_etag_returns_200_and_new_etag_when_changed() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r", name="probe").mock(return_value=httpx.Response(200, json={}))
        mock.get("/repos/o/r/issues/1", name="cond").mock(
            return_value=httpx.Response(
                200,
                json={"number": 1, "title": "hi"},
                headers={"ETag": 'W/"xyz"'},
            )
        )
        c = _GitHubClient(token="ghp_x", owner="o", repo="r")
        await c.open()
        status, new_etag, body = await c.get_with_etag("/repos/o/r/issues/1", etag='W/"abc"')
        assert status == 200
        assert new_etag == 'W/"xyz"'
        assert body == {"number": 1, "title": "hi"}
        await c.close()
