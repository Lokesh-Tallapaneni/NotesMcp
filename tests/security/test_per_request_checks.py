"""The session cookie and the trust policy are each worked out once per request."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from notesmcp.security import middleware, trust
from notesmcp.security.session import COOKIE_NAME, issue
from notesmcp.security.settings_store import AppSettings


class _CountingStore:
    def __init__(self) -> None:
        self.reads = 0

    async def snapshot(self) -> AppSettings:
        self.reads += 1
        return AppSettings()


def _request(store: _CountingStore, cookie: str) -> SimpleNamespace:
    app_state = SimpleNamespace(master_key=SimpleNamespace(value="k"), app_settings_store=store)
    return SimpleNamespace(
        app=SimpleNamespace(state=app_state), state=SimpleNamespace(), cookies={COOKIE_NAME: cookie}
    )


async def test_the_session_cookie_is_checked_once_per_request() -> None:
    store = _CountingStore()
    request = _request(store, issue(master_key="k"))
    assert await middleware.has_valid_session(request) is True
    assert await middleware.has_valid_session(request) is True
    assert store.reads == 1


async def test_a_new_request_checks_its_cookie_again() -> None:
    store = _CountingStore()
    cookie = issue(master_key="k")
    await middleware.has_valid_session(_request(store, cookie))
    await middleware.has_valid_session(_request(store, cookie))
    assert store.reads == 2


def test_the_trust_policy_is_read_once_per_request(monkeypatch: pytest.MonkeyPatch) -> None:
    reads = 0
    real = trust.TrustPolicy.from_env

    def counting() -> trust.TrustPolicy:
        nonlocal reads
        reads += 1
        return real()

    monkeypatch.setattr(trust.TrustPolicy, "from_env", staticmethod(counting))
    request = SimpleNamespace(state=SimpleNamespace())
    assert trust.request_policy(request) is trust.request_policy(request)
    assert reads == 1
