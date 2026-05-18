import httpx
import pytest
import respx

from notesmcp.adapters.github.client import _GitHubClient
from notesmcp.core.errors import ConfigError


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


async def test_open_with_unknown_repo_raises_config_error() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r").mock(
            return_value=httpx.Response(404, json={"message": "Not Found"})
        )
        c = _GitHubClient(token="ghp_test", owner="o", repo="r")
        with pytest.raises(ConfigError, match=r"repository .* not found"):
            await c.open()


async def test_rate_limit_remaining_recorded_from_probe() -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r").mock(return_value=httpx.Response(
            200, json={},
            headers={"X-RateLimit-Remaining": "4999", "X-RateLimit-Reset": "1700000000"},
        ))
        c = _GitHubClient(token="ghp_test", owner="o", repo="r")
        await c.open()
        assert c.ratelimit_remaining == 4999
        assert c.ratelimit_resets_at is not None
        await c.close()
