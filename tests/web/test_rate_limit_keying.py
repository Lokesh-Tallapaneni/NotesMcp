"""Rate-limit buckets: a verified API key, else a session, else the client (pages apart)."""

from __future__ import annotations

import asyncio
import secrets

import pytest
from veloce import FixedWindow, TestClient

from notesmcp.security import api_key_middleware as akmw
from notesmcp.security import api_keys as ak
from notesmcp.web import app as app_module
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

_ROUTE = "/api/v1/messages/peers/me"
_LIMIT = 2


def _client(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, str, str]:
    """Client whose register route allows ``_LIMIT`` calls per bucket, plus two tokens."""
    monkeypatch.setitem(
        app_module._RATE_LIMIT_OVERRIDES, _ROUTE, FixedWindow(limit=_LIMIT, window=60)
    )
    svc = asyncio.run(_build_aggregator())
    first = asyncio.run(ak.mint(svc.cache, label="agent-a"))
    second = asyncio.run(ak.mint(svc.cache, label="agent-b"))
    return TestClient(create_app(service=svc)), first.token, second.token


def _register(client: TestClient, token: str | None) -> int:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    # Each key its own name: two working keys may not share one.
    name = f"agent {token[5:13]}" if token else "agent"
    r = client.post(_ROUTE, json={"display_name": name}, headers=headers)
    return r.status_code


def _random_token() -> str:
    """Structurally valid token that no row backs."""
    return f"nmcp_{secrets.token_urlsafe(8)[:8]}.{secrets.token_urlsafe(32)}"


@pytest.mark.parametrize("loopback", [True, False])
def test_distinct_keys_do_not_share_a_budget(
    monkeypatch: pytest.MonkeyPatch, loopback: bool
) -> None:
    client, first, second = _client(monkeypatch)
    if not loopback:
        monkeypatch.setattr(akmw, "_is_loopback_client", lambda _req: False)

    assert [_register(client, first) for _ in range(_LIMIT)] == [200] * _LIMIT
    assert _register(client, first) == 429
    assert _register(client, second) == 200


def test_tokenless_requests_use_the_address_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    client, first, _second = _client(monkeypatch)

    assert [_register(client, None) for _ in range(_LIMIT)] == [200] * _LIMIT
    assert _register(client, None) == 429
    assert _register(client, first) == 200


def test_invalid_tokens_are_rejected_before_any_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _first, _second = _client(monkeypatch)

    assert [_register(client, _random_token()) for _ in range(_LIMIT + 1)] == [401] * (_LIMIT + 1)


def test_invalid_tokens_neither_spend_nor_refill_the_address_bucket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _first, _second = _client(monkeypatch)

    assert [_register(client, _random_token()) for _ in range(5)] == [401] * 5
    assert [_register(client, None) for _ in range(_LIMIT)] == [200] * _LIMIT
    assert _register(client, None) == 429
    assert _register(client, _random_token()) == 401


def test_a_browser_page_does_not_share_a_bucket_with_a_local_script(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _first, _second = _client(monkeypatch)
    page = {"Sec-Fetch-Site": "same-origin"}

    def page_call() -> int:
        r = client.post(_ROUTE, json={"display_name": "agent"}, headers=page)
        return r.status_code

    assert [_register(client, None) for _ in range(_LIMIT)] == [200] * _LIMIT
    assert _register(client, None) == 429  # the script spent its budget
    assert [page_call() for _ in range(_LIMIT)] == [200] * _LIMIT  # the page still works
    assert page_call() == 429  # and has a budget of its own
