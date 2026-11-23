"""Dropbox and Google Drive trade a stored refresh token for short-lived access tokens."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import httpx
import pytest
import respx
from httpx import Response

from notesmcp.adapters.blob._http_store import HttpBlobStoreBase
from notesmcp.adapters.blob.dropbox_store import _DropboxStore
from notesmcp.adapters.blob.gdrive_store import _GoogleDriveStore
from notesmcp.core.errors import AdapterError, ConfigError


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@dataclass(frozen=True)
class _Case:
    name: str
    token_url: str
    probe: tuple[str, str]
    download: tuple[str, str]
    bad_client_hint: str

    def build(self, clock: _Clock) -> HttpBlobStoreBase:
        if self.name == "dropbox":
            return _DropboxStore(
                app_key="key",
                app_secret="secret",
                refresh_token="refresh",
                path="/n.json",
                clock=clock,
            )
        return _GoogleDriveStore(
            client_id="key",
            client_secret="secret",
            refresh_token="refresh",
            file_id="f1",
            clock=clock,
        )


_CASES = [
    _Case(
        name="dropbox",
        token_url="https://api.dropboxapi.com/oauth2/token",
        probe=("POST", "https://api.dropboxapi.com/2/users/get_current_account"),
        download=("POST", "https://content.dropboxapi.com/2/files/download"),
        bad_client_hint="app key or app secret",
    ),
    _Case(
        name="gdrive",
        token_url="https://oauth2.googleapis.com/token",
        probe=("GET", "https://www.googleapis.com/drive/v3/files/f1"),
        download=("GET", "https://www.googleapis.com/drive/v3/files/f1?alt=media"),
        bad_client_hint="client ID or client secret",
    ),
]


def _token(value: str, expires_in: int = 14400) -> Response:
    return Response(
        200, json={"access_token": value, "token_type": "bearer", "expires_in": expires_in}
    )


def _route(method: str, url: str) -> respx.Route:
    return respx.route(method=method, url=url)


@pytest.fixture(params=_CASES, ids=lambda c: c.name)
def case(request: pytest.FixtureRequest) -> _Case:
    return request.param  # type: ignore[no-any-return]


@respx.mock
async def test_open_exchanges_the_refresh_token_then_probes_with_the_access_token(
    case: _Case,
) -> None:
    token = respx.post(case.token_url).mock(return_value=_token("access-1"))
    probe = _route(*case.probe).mock(return_value=Response(200, json={}))
    store = case.build(_Clock())
    await store.open()
    await store.close()

    form = parse_qs(token.calls.last.request.content.decode())
    assert form["grant_type"] == ["refresh_token"]
    assert form["refresh_token"] == ["refresh"]
    assert form["client_id"] == ["key"]
    assert form["client_secret"] == ["secret"]
    assert probe.calls.last.request.headers["Authorization"] == "Bearer access-1"


@respx.mock
async def test_the_access_token_is_reused_until_shortly_before_expiry(case: _Case) -> None:
    token = respx.post(case.token_url).mock(side_effect=[_token("a1", 3600), _token("a2", 3600)])
    probe = _route(*case.probe).mock(return_value=Response(200, json={}))
    clock = _Clock()
    store = case.build(clock)
    await store.open()
    await store.call(lambda http: http.request(case.probe[0], case.probe[1]))
    assert token.call_count == 1

    clock.now += timedelta(seconds=3600 - 30)
    await store.call(lambda http: http.request(case.probe[0], case.probe[1]))
    await store.close()

    assert token.call_count == 2
    assert probe.calls.last.request.headers["Authorization"] == "Bearer a2"


@respx.mock
async def test_a_401_refreshes_once_and_retries(case: _Case) -> None:
    respx.post(case.token_url).mock(side_effect=[_token("old"), _token("new")])
    # Registered before the probe: on Drive the probe URL also matches the download.
    download = _route(*case.download).mock(
        side_effect=[Response(401), Response(200, content=b"{}")]
    )
    _route(*case.probe).mock(return_value=Response(200, json={}))
    store = case.build(_Clock())
    await store.open()
    assert await store.download() == b"{}"
    await store.close()
    assert download.calls.last.request.headers["Authorization"] == "Bearer new"


@respx.mock
async def test_a_second_401_after_refresh_is_an_auth_failure(case: _Case) -> None:
    token = respx.post(case.token_url).mock(return_value=_token("t"))
    _route(*case.probe).mock(return_value=Response(401))
    store = case.build(_Clock())
    with pytest.raises(ConfigError, match="auth failed"):
        await store.open()
    assert token.call_count == 2


@pytest.mark.parametrize(
    ("status", "error", "expected"),
    [
        (400, "invalid_client", "rejected"),
        (401, "invalid_client", "rejected"),
        (400, "invalid_grant", "refresh token is revoked or expired"),
    ],
)
@respx.mock
async def test_a_failed_exchange_names_the_cause(
    case: _Case, status: int, error: str, expected: str
) -> None:
    respx.post(case.token_url).mock(return_value=Response(status, json={"error": error}))
    probe = _route(*case.probe).mock(return_value=Response(200, json={}))
    store = case.build(_Clock())
    with pytest.raises(ConfigError, match=expected) as ei:
        await store.open()
    if error == "invalid_client":
        assert case.bad_client_hint in str(ei.value)
    assert not probe.called
    assert store._http is None


@pytest.mark.parametrize(
    "response",
    [
        Response(500),
        Response(400, json={"error": "unsupported_grant_type"}),
        Response(200, json={"token_type": "bearer"}),
        Response(200, text="<html>"),
    ],
)
@respx.mock
async def test_an_unexpected_exchange_answer_is_an_adapter_error(
    case: _Case, response: Response
) -> None:
    respx.post(case.token_url).mock(return_value=response)
    store = case.build(_Clock())
    with pytest.raises(AdapterError, match="token exchange failed"):
        await store.open()


@respx.mock
async def test_an_unreachable_token_endpoint_names_the_service(case: _Case) -> None:
    respx.post(case.token_url).mock(side_effect=httpx.ConnectError("down"))
    store = case.build(_Clock())
    with pytest.raises(AdapterError, match="cannot reach"):
        await store.open()
