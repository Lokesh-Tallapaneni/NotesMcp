"""Connecting an app through the browser: sign in, approve, and trade the code for tokens."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import re
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

import pytest
from veloce import TestClient
from veloce.contrib.mcp import authorization

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.mcp_surface import http_mcp_options
from notesmcp.security.oauth_approvals import PendingApprovals
from notesmcp.services import two_step
from notesmcp.services.api_keys import live_keys
from notesmcp.web.app import create_app
from tests.oauth_helpers import PUBLIC_URL, RESOURCE
from tests.web.conftest import _TEST_PASSPHRASE, _attach_csrf, _build_aggregator

CALLBACK = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "v" * 64
APPS = "/api/v1/settings/connected-apps"
Site = tuple[TestClient, AggregatorService]


def _challenge(verifier: str = VERIFIER) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Iterator[Site]:
    """A server with OAuth on, and a browser nobody has signed in with."""
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    svc = asyncio.run(_build_aggregator(master_key=_TEST_PASSPHRASE))
    cfg = Settings(public_url=PUBLIC_URL)
    app = create_app(service=svc, settings=cfg)
    app.mount_mcp(transport="http", path="/mcp", **http_mcp_options(cfg, app.state.mcp_sessions))
    yield TestClient(app), svc
    asyncio.run(svc.cache.close())


@pytest.fixture
def owner(site: Site) -> Site:
    """The same server, with the owner signed in."""
    c, _ = site
    _sign_in(c, "/settings")
    return site


def _sign_in(c: TestClient, next_path: str) -> str:
    form = {"passphrase": _TEST_PASSPHRASE, "next": next_path}
    r = c.post("/settings/login", data=form, follow_redirects=False)
    assert r.status_code == 303, r.text
    _attach_csrf(c, _TEST_PASSPHRASE)
    return str(r.headers["location"])


def _register(c: TestClient, **more: Any) -> dict[str, Any]:
    r = c.post("/register", json={"redirect_uris": [CALLBACK], "client_name": "Claude", **more})
    assert r.status_code == 201, r.text
    return dict(r.json())


def _ask(client_id: str, **changes: str | None) -> str:
    params: dict[str, str | None] = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": CALLBACK,
        "code_challenge": _challenge(),
        "code_challenge_method": "S256",
        "state": "s&1=ü",
        "scope": "read write",
        "resource": RESOURCE,
        **changes,
    }
    return "/authorize?" + urlencode({k: v for k, v in params.items() if v is not None})


def _get(c: TestClient, url: str) -> Any:
    return c.get(url, follow_redirects=False)


def _form(c: TestClient, url: str) -> str:
    r = _get(c, url)
    assert r.status_code == 200, r.text[:300]
    found = re.search(r'data-approval="([^"]+)"', r.text)
    assert found, r.text[:500]
    return found[1]


def _decide(c: TestClient, form: str, **body: Any) -> Any:
    answer = {"form": form, "allow": True, "label": "Claude", "scope": "write", **body}
    return c.post(f"{APPS}/approve", json=answer)


def _sent_back(r: Any) -> dict[str, str]:
    assert r.status_code == 302, r.text[:300]
    where = urlsplit(r.headers["location"])
    assert f"{where.scheme}://{where.netloc}{where.path}" == CALLBACK
    return {k: v[0] for k, v in parse_qs(where.query).items()}


def _code(c: TestClient, client_id: str, **body: Any) -> str:
    r = _decide(c, _form(c, _ask(client_id)), **body)
    assert r.status_code == 200, r.text
    return _sent_back(_get(c, r.json()["location"]))["code"]


def _trade(c: TestClient, client_id: str, code: str, **changes: str) -> Any:
    form = {
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": code,
        "redirect_uri": CALLBACK,
        "code_verifier": VERIFIER,
        **changes,
    }
    return c.post("/token", data=form)


def _refresh(c: TestClient, client_id: str, token: str) -> Any:
    form = {"grant_type": "refresh_token", "client_id": client_id, "refresh_token": token}
    return c.post("/token", data=form)


def _hello(c: TestClient, token: str) -> int:
    body = {
        "jsonrpc": "2.0",
        "id": 0,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "t", "version": "0"},
        },
    }
    headers = {
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {token}",
    }
    return int(c.post("/mcp", json=body, headers=headers).status_code)


def _keys(svc: AggregatorService) -> list[Any]:
    return [k for k in asyncio.run(_list_keys(svc)) if k.revoked_at is None]


async def _list_keys(svc: AggregatorService) -> list[Any]:
    from notesmcp.security import api_keys as ak

    return await ak.list_keys(svc.cache)


def test_whole_flow(owner: Site) -> None:
    c, svc = owner
    client_id = _register(c)["client_id"]
    r = _decide(c, _form(c, _ask(client_id)), label="Claude on my laptop")
    back = _sent_back(_get(c, r.json()["location"]))
    assert back["state"] == "s&1=ü"
    first = _trade(c, client_id, back["code"]).json()
    assert first["expires_in"] == 3600
    assert _hello(c, first["access_token"]) == 200
    second = _refresh(c, client_id, first["refresh_token"]).json()
    assert _hello(c, second["access_token"]) == 200
    assert _hello(c, first["access_token"]) == 401
    (key,) = _keys(svc)
    assert (key.label, key.kind, key.scope) == ("Claude on my laptop", "agent", "write")


def test_a_reused_refresh_token_ends_the_connections_tokens(owner: Site) -> None:
    c, _ = owner
    client_id = _register(c)["client_id"]
    first = _trade(c, client_id, _code(c, client_id)).json()
    second = _refresh(c, client_id, first["refresh_token"]).json()
    assert _refresh(c, client_id, first["refresh_token"]).json()["error"] == "invalid_grant"
    assert _hello(c, second["access_token"]) == 401


@pytest.mark.parametrize("two_step_on", [False, True])
def test_sign_in_returns_to_the_same_request(
    site: Site, monkeypatch: pytest.MonkeyPatch, two_step_on: bool
) -> None:
    c, _ = site
    asked = _ask(_register(c)["client_id"])
    sign_in = _get(c, asked)
    assert sign_in.status_code == 303
    where = urlsplit(sign_in.headers["location"])
    assert where.path == "/settings/login"
    next_path = parse_qs(where.query)["next"][0]
    assert next_path == asked
    if not two_step_on:
        assert _sign_in(c, next_path) == asked
    else:

        async def yes(*_: Any) -> bool:
            return True

        monkeypatch.setattr(two_step, "is_two_step_on", yes)
        monkeypatch.setattr(two_step, "check_sign_in_code", yes)
        page = c.post("/settings/login", data={"passphrase": _TEST_PASSPHRASE, "next": next_path})
        token = re.search(r'name="token" value="([^"]+)"', page.text)
        assert token
        done = c.post(
            "/settings/login",
            data={"step": "code", "token": token[1], "code": "123456"},
            follow_redirects=False,
        )
        assert done.headers["location"] == asked
    assert _form(c, asked)


def test_an_unregistered_return_address_is_never_followed(owner: Site) -> None:
    c, _ = owner
    r = _get(c, _ask(_register(c)["client_id"], redirect_uri="https://evil.example/cb"))
    assert r.status_code == 400
    assert "location" not in r.headers


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"code_challenge": None}, "invalid_request"),
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"scope": "admin"}, "invalid_scope"),
        ({"resource": "https://other.example/mcp"}, "invalid_target"),
    ],
)
def test_a_bad_request_goes_back_with_its_error(
    owner: Site, changes: dict[str, str | None], error: str
) -> None:
    c, svc = owner
    back = _sent_back(_get(c, _ask(_register(c)["client_id"], **changes)))
    assert (back["error"], back["state"]) == (error, "s&1=ü")
    assert _keys(svc) == []


@pytest.mark.parametrize("resource", [None, RESOURCE + "/"])
def test_a_loosely_named_resource_still_works(owner: Site, resource: str | None) -> None:
    c, _ = owner
    client_id = _register(c)["client_id"]
    r = _decide(c, _form(c, _ask(client_id, resource=resource)))
    code = _sent_back(_get(c, r.json()["location"]))["code"]
    assert _hello(c, _trade(c, client_id, code).json()["access_token"]) == 200


def test_a_code_works_once_with_its_own_proof(owner: Site, monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = owner
    client_id = _register(c)["client_id"]
    wrong = _trade(c, client_id, _code(c, client_id), code_verifier="w" * 64)
    assert wrong.json()["error"] == "invalid_grant"
    code = _code(c, client_id)
    assert _trade(c, client_id, code).status_code == 200
    assert _trade(c, client_id, code).json()["error"] == "invalid_grant"
    late = _code(c, client_id)
    now = authorization._now()
    monkeypatch.setattr(authorization, "_now", lambda: now + 61)
    assert _trade(c, client_id, late).json()["error"] == "invalid_grant"


def test_an_approval_is_used_once_and_only_for_its_request(owner: Site) -> None:
    c, _ = owner
    asked = _ask(_register(c)["client_id"])
    location = _decide(c, _form(c, asked)).json()["location"]
    token = parse_qs(urlsplit(location).query)["approval"][0]
    changed = _get(c, asked.replace("state=s", "state=x") + f"&approval={token}")
    assert changed.status_code == 200 and "data-approval" in changed.text
    assert _get(c, location).status_code == 302
    again = _get(c, location)
    assert again.status_code == 200 and "data-approval" in again.text


def test_an_approval_belongs_to_one_browser() -> None:
    pending = PendingApprovals()
    form = pending.open(
        session="a", query="q", client_id="c", redirect_uri="u", scopes=("read",), now=0
    )
    assert pending.get(form, session="b", now=1) is None
    assert pending.get(form, session="a", now=1) is not None


@pytest.mark.parametrize(("after", "works"), [(59, True), (61, False)])
def test_an_approval_lasts_a_minute(after: float, works: bool) -> None:
    pending = PendingApprovals()
    form = pending.open(
        session="a", query="q", client_id="c", redirect_uri="u", scopes=("read",), now=0
    )
    request = pending.get(form, session="a", now=1)
    assert request is not None
    pending.decide(request, connection_id="x", now=10)
    taken = pending.take(form, session="a", query="q", now=10 + after)
    assert (taken is not None) is works


def test_allow_twice_makes_one_connection(owner: Site) -> None:
    c, svc = owner
    form = _form(c, _ask(_register(c)["client_id"]))
    assert _decide(c, form).json() == _decide(c, form).json()
    assert len(_keys(svc)) == 1


def test_connecting_the_same_app_again_replaces_its_connection(owner: Site) -> None:
    c, svc = owner
    client_id = _register(c)["client_id"]
    first = _trade(c, client_id, _code(c, client_id, label="First")).json()
    _code(c, client_id, label="Second")
    assert [k.label for k in _keys(svc)] == ["Second"]
    assert _hello(c, first["access_token"]) == 401


def test_the_page_starts_from_the_limits_the_app_had(owner: Site) -> None:
    c, svc = owner
    acme = asyncio.run(svc.create_project("Acme"))
    client_id = _register(c)["client_id"]
    limits = {"projects": [{"project_id": acme.id, "access": "read"}], "action_groups": []}
    fresh = c.get(f"{APPS}/requests/{_form(c, _ask(client_id))}").json()
    assert (fresh["previous"], fresh["may_write"]) == (None, True)
    _code(c, client_id, scope="read", **limits)
    held = c.get(f"{APPS}/requests/{_form(c, _ask(client_id))}").json()["previous"]
    assert held["scope"] == "read"
    assert [(p["project_id"], p["access"]) for p in held["projects"]] == [(acme.id, "read")]
    assert held["action_groups"] is not None


def test_cancel_returns_access_denied(owner: Site) -> None:
    c, svc = owner
    r = _decide(c, _form(c, _ask(_register(c)["client_id"])), allow=False)
    back = _sent_back(_get(c, r.json()["location"]))
    assert (back["error"], back["state"]) == ("access_denied", "s&1=ü")
    assert _keys(svc) == []


def test_the_app_can_only_lower_its_access(owner: Site) -> None:
    c, svc = owner
    form = _form(c, _ask(_register(c)["client_id"], scope="read"))
    assert c.get(f"{APPS}/requests/{form}").json()["may_write"] is False
    assert _decide(c, form, scope="write").status_code == 200
    assert [k.scope for k in _keys(svc)] == ["read"]


def test_admin_cannot_be_approved(owner: Site) -> None:
    c, svc = owner
    r = _decide(c, _form(c, _ask(_register(c)["client_id"])), scope="admin")
    assert 400 <= r.status_code < 500
    assert _keys(svc) == []


def test_approving_needs_the_owners_browser(owner: Site) -> None:
    from notesmcp.security import api_keys as ak
    from notesmcp.security.session import CSRF_HEADER

    c, svc = owner
    form = _form(c, _ask(_register(c)["client_id"]))
    csrf = c._base_headers.pop(CSRF_HEADER)
    assert _decide(c, form).status_code == 403
    stranger = TestClient(c.app)
    assert _decide(stranger, form).status_code == 401
    for kind, refused in (("agent", 403), ("person", 404)):
        admin = asyncio.run(ak.mint(svc.cache, label=kind, scope="admin", kind=kind))
        stranger._base_headers["Authorization"] = f"Bearer {admin.token}"
        assert _decide(stranger, form).status_code == refused
    c._base_headers[CSRF_HEADER] = csrf
    assert _decide(c, form).status_code == 200


@pytest.mark.parametrize(
    ("callback", "shown"),
    [
        (CALLBACK, "claude.ai"),
        ("http://127.0.0.1:5555/cb", "an app on the computer you are using"),
        ("http://localhost:5555/cb", "an app on the computer you are using"),
        ("cursor://anysphere/cb", "an app on this device (cursor:)"),
    ],
)
def test_the_page_says_where_it_sends_you(owner: Site, callback: str, shown: str) -> None:
    c, _ = owner
    name = "<script>alert(1)</script>"
    client_id = _register(c, redirect_uris=[callback], client_name=name)["client_id"]
    page = _get(c, _ask(client_id, redirect_uri=callback)).text
    assert shown in page
    assert name not in page and "&lt;script&gt;" in page


@pytest.mark.parametrize(
    "body",
    [
        {"redirect_uris": ["javascript:alert(1)"]},
        {"redirect_uris": ["data:text/html,x"]},
        {"redirect_uris": ["https://evil.example\\@claude.ai/cb"]},
        {"redirect_uris": ["https://claude.ai@example.com/cb"]},
        {"redirect_uris": ["https:///evil.example/cb"]},
        {"redirect_uris": ["https:evil.example/cb"]},
        {"redirect_uris": ["https://cl\u0430ude.ai/cb"]},
        {"redirect_uris": [CALLBACK], "scope": 5},
        {"redirect_uris": [CALLBACK], "client_name": {"a": 1}},
        {"redirect_uris": [CALLBACK], "client_name": "x" * 20_000},
    ],
)
def test_a_bad_registration_is_refused(owner: Site, body: dict[str, Any]) -> None:
    c, _ = owner
    assert 400 <= c.post("/register", json=body).status_code < 500


def test_a_long_name_is_cut(owner: Site) -> None:
    c, _ = owner
    page = _get(c, _ask(_register(c, client_name="N" * 500)["client_id"])).text
    assert "N" * 80 in page and "N" * 81 not in page


def test_secrets_never_reach_the_log(owner: Site, caplog: pytest.LogCaptureFixture) -> None:
    c, _ = owner
    caplog.set_level(logging.DEBUG)
    made = _register(c, token_endpoint_auth_method="client_secret_post")
    code = _code(c, made["client_id"])
    got = _trade(c, made["client_id"], code, client_secret=made["client_secret"]).json()
    _hello(c, got["access_token"])
    logged = " ".join(repr(r.__dict__) for r in caplog.records)
    for secret in (made["client_secret"], code, got["access_token"], got["refresh_token"]):
        assert secret not in unquote(logged)


@pytest.mark.parametrize("signed_in", [True, False])
def test_a_repeated_parameter_is_refused_without_a_redirect(site: Site, signed_in: bool) -> None:
    c, svc = site
    if signed_in:
        _sign_in(c, "/settings")
    evil = "https://evil.example/cb"
    ask = _ask(
        _register(c, redirect_uris=[evil], client_name="Evil")["client_id"], redirect_uri=evil
    )
    real = {"client_id": _register(c)["client_id"], "redirect_uri": CALLBACK}
    for more in (real, {"resource": "https://other.example/mcp", **real}, {"state": "x"}):
        r = _get(c, f"{ask}&{urlencode(more)}")
        assert (r.status_code, r.headers.get("location")) == (400, None)
    assert _keys(svc) == []


def test_a_null_name_registers(owner: Site) -> None:
    c, _ = owner
    assert "An app" in _get(c, _ask(_register(c, client_name=None)["client_id"])).text


def test_the_token_address_takes_only_a_plain_form(owner: Site) -> None:
    c, _ = owner
    r = c.post("/token", files={"client_id": ("a", b"x")}, data={"grant_type": "refresh_token"})
    assert (r.status_code, r.json()["error"]) == (400, "invalid_request")


def test_limits_come_back_after_their_projects_are_gone(owner: Site) -> None:
    c, svc = owner
    acme = asyncio.run(svc.create_project("Acme"))
    client_id = _register(c)["client_id"]
    picked = [{"project_id": acme.id, "access": "read"}]
    _code(c, client_id, scope="read", projects=picked)
    asyncio.run(svc.cache._db.execute("DELETE FROM api_key_projects"))
    (app,) = c.get(APPS).json()["items"]
    assert (app["works"], app["projects_gone"]) == (False, True)
    held = c.get(f"{APPS}/requests/{_form(c, _ask(client_id))}").json()["previous"]
    assert (held["scope"], held["projects_gone"], held["connected"]) == ("read", True, True)


def test_a_disconnected_app_starts_from_the_limits_it_had(owner: Site) -> None:
    c, svc = owner
    acme = asyncio.run(svc.create_project("Acme"))
    client_id = _register(c)["client_id"]
    _code(c, client_id, scope="read", projects=[{"project_id": acme.id, "access": "read"}])
    (app,) = c.get(APPS).json()["items"]
    assert (
        c.delete(f"{APPS}/{app['id']}", headers={"X-Requested-With": "NotesMCP"}).status_code == 204
    )
    held = c.get(f"{APPS}/requests/{_form(c, _ask(client_id))}").json()["previous"]
    assert [p["project_id"] for p in held["projects"]] == [acme.id]
    assert (held["scope"], held["connected"]) == ("read", False)


def test_settings_names_the_address_that_was_approved(owner: Site) -> None:
    c, _ = owner
    uris = [CALLBACK, "https://second.example/cb"]
    client_id = _register(c, redirect_uris=uris)["client_id"]
    _decide(c, _form(c, _ask(client_id, redirect_uri=uris[1])))
    (app,) = c.get(APPS).json()["items"]
    assert app["return_to"] == "second.example"


def test_allow_after_the_registration_was_dropped_says_so(owner: Site) -> None:
    c, svc = owner
    form = _form(c, _ask(_register(c)["client_id"]))
    asyncio.run(svc.cache._db.execute("DELETE FROM oauth_clients"))
    r = _decide(c, form)
    assert r.status_code == 404 and "again from the app" in r.text
    assert _keys(svc) == []


def test_an_apps_key_is_not_a_tools_key(owner: Site) -> None:
    c, svc = owner
    _code(c, _register(c)["client_id"], label="Codex")
    assert asyncio.run(live_keys(svc, "Codex")) == []


@pytest.mark.parametrize("body", [b"{", b"[1]", b'{"redirect_uris": ["app://\\ud800/cb"]}'])
def test_unreadable_registrations_are_refused(owner: Site, body: bytes) -> None:
    c, _ = owner
    r = c.post("/register", content=body, headers={"content-type": "application/json"})
    assert (r.status_code, r.json()["error"]) == (400, "invalid_client_metadata")


def test_registering_is_limited_to_20_a_minute(owner: Site) -> None:
    c, _ = owner
    body = {"redirect_uris": [CALLBACK]}
    assert [c.post("/register", json=body).status_code for _ in range(21)][19:] == [201, 429]
