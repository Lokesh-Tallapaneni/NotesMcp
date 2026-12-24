from __future__ import annotations

import pytest

from notesmcp.security.errors import Forbidden, SessionExpired
from notesmcp.security.middleware import (
    _check,
    _origin_allowed,
    build_gate,
    ip_allowed,
    request_origin,
)


def test_ip_allowed_empty_means_all() -> None:
    assert ip_allowed("8.8.8.8", ()) is True


def test_ip_allowed_cidr() -> None:
    assert ip_allowed("192.168.1.50", ("192.168.1.0/24",)) is True
    assert ip_allowed("10.0.0.5", ("192.168.1.0/24",)) is False


def test_ip_allowed_invalid_input() -> None:
    assert ip_allowed("not-an-ip", ("10.0.0.0/8",)) is False
    assert ip_allowed("", ("10.0.0.0/8",)) is False


def test_ip_allowed_multiple_cidrs() -> None:
    cidrs = ("10.0.0.0/8", "172.16.0.0/12")
    assert ip_allowed("10.5.5.5", cidrs) is True
    assert ip_allowed("172.20.1.1", cidrs) is True
    assert ip_allowed("192.168.1.1", cidrs) is False


def test_origin_allowed_empty_means_all() -> None:
    assert _origin_allowed("http://a", ()) is True


def test_origin_allowed_no_origin_means_all() -> None:
    assert _origin_allowed(None, ("http://a",)) is True


def test_origin_allowed_exact() -> None:
    assert _origin_allowed("http://a", ("http://a",)) is True
    assert _origin_allowed("http://b", ("http://a",)) is False


class _FakeRequest:
    def __init__(self, headers: dict[str, str]) -> None:
        self.headers = headers


def test_request_origin_uses_origin_header() -> None:
    assert request_origin(_FakeRequest({"origin": "http://a/"})) == "http://a"  # type: ignore[arg-type]


def test_request_origin_falls_back_to_referer() -> None:
    assert (
        request_origin(_FakeRequest({"referer": "https://x.com/path"}))  # type: ignore[arg-type]
        == "https://x.com"
    )


def test_request_origin_none_when_neither() -> None:
    assert request_origin(_FakeRequest({})) is None  # type: ignore[arg-type]


def test_request_origin_invalid_referer_returns_none() -> None:
    assert request_origin(_FakeRequest({"referer": "not-a-url"})) is None  # type: ignore[arg-type]


# --- gate() exception-raising contract ---


class _SettingsSnapshot:
    def __init__(
        self,
        *,
        allowed_ips=(),
        allowed_origins=(),
        require_master_key_for_dashboard=False,
        trust_proxy_headers=False,
    ):
        self.allowed_ips = allowed_ips
        self.allowed_origins = allowed_origins
        self.require_master_key_for_dashboard = require_master_key_for_dashboard
        self.trust_proxy_headers = trust_proxy_headers
        self.session_epoch = 0
        self.signed_out_sessions = frozenset()


class _FakeStore:
    def __init__(self, snap: _SettingsSnapshot) -> None:
        self._snap = snap

    async def snapshot(self) -> _SettingsSnapshot:
        return self._snap


class _FakeClient:
    def __init__(self, host: str) -> None:
        self.host = host


class _FakeURL:
    def __init__(self, path: str) -> None:
        self.path = path


class _GateRequest:
    def __init__(
        self,
        *,
        path: str = "/dashboard",
        client_host: str = "1.2.3.4",
        headers=None,
        cookies=None,
    ) -> None:
        self.url = _FakeURL(path)
        self.client = _FakeClient(client_host)
        self.headers = headers or {}
        self.cookies = cookies or {}


async def _identity_next(request):  # type: ignore[no-untyped-def]
    return "ok"


def test_check_raises_forbidden_ip() -> None:
    snap = _SettingsSnapshot(allowed_ips=("10.0.0.0/8",))
    with pytest.raises(Forbidden) as exc:
        _check(_GateRequest(client_host="1.2.3.4"), snap)  # type: ignore[arg-type]
    assert exc.value.reason == "ip_not_allowed"


def test_check_raises_forbidden_origin() -> None:
    snap = _SettingsSnapshot(allowed_origins=("http://allowed",))
    req = _GateRequest(headers={"origin": "http://denied"})
    with pytest.raises(Forbidden) as exc:
        _check(req, snap)  # type: ignore[arg-type]
    assert exc.value.reason == "origin_not_allowed"


def test_check_raises_session_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "k")
    snap = _SettingsSnapshot(require_master_key_for_dashboard=True)
    req = _GateRequest(path="/today")
    with pytest.raises(SessionExpired) as exc:
        _check(req, snap)  # type: ignore[arg-type]
    assert exc.value.next_path == "/today"


@pytest.mark.asyncio
async def test_gate_returns_403_response_for_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_DISABLE_GATING", raising=False)
    gate = build_gate(_FakeStore(_SettingsSnapshot(allowed_ips=("10.0.0.0/8",))))  # type: ignore[arg-type]
    resp = await gate(_GateRequest(client_host="1.2.3.4"), _identity_next)  # type: ignore[arg-type]
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_gate_returns_303_for_session_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_DISABLE_GATING", raising=False)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "k")
    snap = _SettingsSnapshot(require_master_key_for_dashboard=True)
    gate = build_gate(_FakeStore(snap))  # type: ignore[arg-type]
    resp = await gate(_GateRequest(path="/today"), _identity_next)  # type: ignore[arg-type]
    assert resp.status_code == 303


@pytest.mark.asyncio
async def test_gate_passes_through_login(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_DISABLE_GATING", raising=False)
    snap = _SettingsSnapshot(allowed_ips=("10.0.0.0/8",))
    gate = build_gate(_FakeStore(snap))  # type: ignore[arg-type]
    result = await gate(
        _GateRequest(path="/settings/login", client_host="1.2.3.4"),  # type: ignore[arg-type]
        _identity_next,
    )
    assert result == "ok"


@pytest.mark.asyncio
async def test_gate_disabled_env_bypasses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_DISABLE_GATING", "1")
    snap = _SettingsSnapshot(allowed_ips=("10.0.0.0/8",))
    gate = build_gate(_FakeStore(snap))  # type: ignore[arg-type]
    result = await gate(_GateRequest(client_host="1.2.3.4"), _identity_next)  # type: ignore[arg-type]
    assert result == "ok"


# --- N-001 regression suite: master-key resolution + gate exemptions -------


class _FakeApp:
    def __init__(self, master_key: object | None) -> None:
        class _State:
            pass

        self.state = _State()
        if master_key is not None:
            self.state.master_key = master_key


class _FakeMasterKey:
    def __init__(self, value: str) -> None:
        self.value = value


def _req(path: str = "/dashboard", *, app: object, cookies: dict[str, str] | None = None) -> object:
    class _URL:
        def __init__(self, p: str) -> None:
            self.path = p

    class _Req:
        def __init__(self) -> None:
            self.url = _URL(path)
            self.app = app
            self.cookies = cookies or {}
            self.headers: dict[str, str] = {}
            self.client = None

    return _Req()


def test_resolve_master_key_prefers_app_state(monkeypatch: pytest.MonkeyPatch) -> None:
    from notesmcp.security.request_context import resolve_master_key

    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "env-key")
    req = _req(app=_FakeApp(_FakeMasterKey("file-key")))
    assert resolve_master_key(req) == "file-key"


def test_resolve_master_key_env_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from notesmcp.security.request_context import resolve_master_key

    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "env-key")
    assert resolve_master_key(_req(app=_FakeApp(None))) == "env-key"


def test_session_check_accepts_cookie_signed_with_file_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The live-repro'd lockout: file-sourced key + gate on + valid cookie."""
    from notesmcp.security.middleware import _check
    from notesmcp.security.session import COOKIE_NAME, issue
    from notesmcp.security.settings_store import AppSettings

    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    cookie = issue(master_key="file-key")
    req = _req(app=_FakeApp(_FakeMasterKey("file-key")), cookies={COOKIE_NAME: cookie})
    cfg = AppSettings(require_master_key_for_dashboard=True)
    _check(req, cfg)  # must NOT raise SessionExpired


def test_session_check_skips_api_and_mcp_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    from notesmcp.security.middleware import _check
    from notesmcp.security.settings_store import AppSettings

    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    cfg = AppSettings(require_master_key_for_dashboard=True)
    for path in ("/api/v1/items", "/mcp", "/mcp/sub"):
        _check(_req(path, app=_FakeApp(_FakeMasterKey("k"))), cfg)  # no raise


async def test_gate_exempts_health_and_webhooks(monkeypatch: pytest.MonkeyPatch) -> None:
    from notesmcp.security.settings_store import AppSettings

    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    monkeypatch.delenv("NOTESMCP_DISABLE_GATING", raising=False)

    class _Store:
        async def snapshot(self) -> AppSettings:
            return AppSettings(require_master_key_for_dashboard=True, allowed_ips=("10.0.0.0/8",))

    async def call_next(request: object) -> str:
        return "passed"

    gate = build_gate(_Store())  # type: ignore[arg-type]
    for path in ("/healthz", "/webhooks/github", "/static/ds.js"):
        req = _req(path, app=_FakeApp(None))
        assert await gate(req, call_next) == "passed", path  # type: ignore[arg-type]
