"""C2 (design C02): the console welcome block, the one-time /setup page and the quiet source log."""

from __future__ import annotations

import asyncio
import logging

import pytest
from veloce import TestClient

from notesmcp.entrypoint import _print_welcome
from notesmcp.startup import key_location, open_url, welcome_banner
from notesmcp.web.app import create_app
from tests.web.conftest import _TEST_PASSPHRASE, _build_aggregator

GOOD = "my-first-password-1"


def _app(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    svc = asyncio.run(_build_aggregator())
    app = create_app(service=svc)
    return app, svc, str(app.state.setup_token)


def test_s01_the_banner_names_the_address_the_setup_link_and_the_key_file() -> None:
    text = welcome_banner(
        base_url="http://127.0.0.1:8765",
        setup_url="http://127.0.0.1:8765/setup?token=abc",
        key_where=key_location("file", "/srv/notes-data/master.key"),
    )
    assert "NotesMCP is running." in text and "Open      http://127.0.0.1:8765" in text
    assert "/setup?token=abc" in text and "/srv/notes-data/master.key" in text
    assert "WARNING" not in text


def test_s01_once_a_password_exists_the_banner_points_at_sign_in() -> None:
    text = welcome_banner(base_url="http://h:1", setup_url=None, key_where="k")
    assert "/setup" not in text and "http://h:1/settings/login" in text


@pytest.mark.parametrize(
    ("host", "shown"),
    [
        ("0.0.0.0", "127.0.0.1"),
        ("::", "127.0.0.1"),
        ("203.0.113.9", "203.0.113.9"),
        ("127.0.0.1", "127.0.0.1"),
    ],
)
def test_s01_a_wildcard_bind_is_opened_through_loopback(host: str, shown: str) -> None:
    assert open_url(host, 8765) == f"http://{shown}:8765"


def test_s01_an_env_master_key_is_described_without_a_path() -> None:
    assert "NOTESMCP_MASTER_KEY" in key_location("env", None)


def test_s01_the_server_prints_the_welcome_with_a_token_only_on_a_first_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    app, svc, token = _app(monkeypatch)
    settings = svc._settings
    master = type("K", (), {"source": "file", "path": "/k/master.key"})()
    asyncio.run(_print_welcome(app, svc, settings, master))
    first = capsys.readouterr().out
    assert f"/setup?token={token}" in first and "/k/master.key" in first
    asyncio.run(app.state.app_settings_store.set_password_hash("scrypt$x"))
    asyncio.run(_print_welcome(app, svc, settings, master))
    assert "/setup" not in capsys.readouterr().out


def test_s02_setup_needs_the_console_token(monkeypatch: pytest.MonkeyPatch) -> None:
    app, _, token = _app(monkeypatch)
    c = TestClient(app)
    assert c.get("/setup").status_code == 403
    assert c.get("/setup?token=wrong").status_code == 403
    page = c.get(f"/setup?token={token}")
    assert page.status_code == 200 and "Choose a sign-in password" in page.text
    # Step 1 of the counter, and the password can be shown to check it.
    assert '<li aria-current="step">Sign-in</li>' in page.text
    assert 'data-reveal="password"' in page.text and "style=" not in page.text
    assert (
        c.post("/setup", data={"token": "wrong", "password": GOOD, "confirm": GOOD}).status_code
        == 403
    )


def test_s02_setup_refuses_a_remote_visitor_even_with_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NOTESMCP_TRUSTED_PROXIES", "127.0.0.1")
    app, _, token = _app(monkeypatch)
    page = TestClient(app).get(f"/setup?token={token}", headers={"X-Forwarded-For": "203.0.113.7"})
    assert page.status_code == 403 and "only on this computer" in page.text


@pytest.mark.parametrize(
    ("query", "heading"),
    [("", "Finish setting up NotesMCP"), ("?token=wrong", "This setup link has expired")],
)
def test_s02_on_this_computer_a_missing_code_is_named_not_the_place(
    monkeypatch: pytest.MonkeyPatch, query: str, heading: str
) -> None:
    app, _, _token = _app(monkeypatch)
    page = TestClient(app).get(f"/setup{query}")
    assert page.status_code == 403
    assert heading in page.text and "only on this computer" not in page.text
    # Where the link is, for each way of running NotesMCP, and the two ways round it.
    assert "First time? Choose a sign-in password" in page.text
    assert "docker logs" in page.text and "service's log" in page.text
    assert 'href="/settings/login"' in page.text and 'href="/setup/later"' in page.text


def test_s02_the_first_screen_is_setup_until_a_password_is_chosen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, _, _token = _app(monkeypatch)
    c = TestClient(app)
    assert c.get("/", follow_redirects=False).headers["location"] == "/setup"
    asyncio.run(app.state.app_settings_store.set_password_hash("scrypt$x"))
    assert c.get("/", follow_redirects=False).headers["location"] == "/today"


def test_s02_do_this_later_opens_today_in_this_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    app, _, token = _app(monkeypatch)
    c = TestClient(app)
    later = c.get("/setup/later", follow_redirects=False)
    assert later.status_code == 303 and later.headers["location"] == "/today"
    cookie = later.headers.get("set-cookie") or ""
    assert "nm_setup_later=1" in cookie and "HttpOnly" in cookie
    assert (
        c.get("/", follow_redirects=False, headers={"Cookie": "nm_setup_later=1"}).headers[
            "location"
        ]
        == "/today"
    )
    # Putting it off does not spend the link.
    assert c.get(f"/setup?token={token}").status_code == 200


def test_s02_sign_in_without_a_password_points_at_the_setup_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, _, _token = _app(monkeypatch)
    page = TestClient(app).get("/settings/login")
    assert 'href="/setup"' in page.text and "Set a password</a>" in page.text


def test_s01_the_banner_names_a_settings_tab_that_exists() -> None:
    text = welcome_banner(base_url="http://h:1", setup_url=None, key_where="k")
    assert "Settings > MCP server" in text and "http://h:1/welcome" in text
    assert "Settings -> Connect" not in text


@pytest.mark.parametrize(
    ("password", "confirm", "message"),
    [("short", "short", "at least 10"), (GOOD, "different-pass-9", "does not match")],
)
def test_s03_setup_validates_the_password(
    monkeypatch: pytest.MonkeyPatch, password: str, confirm: str, message: str
) -> None:
    app, _svc, token = _app(monkeypatch)
    r = TestClient(app).post(
        "/setup", data={"token": token, "password": password, "confirm": confirm}
    )
    assert r.status_code == 400 and message in r.text
    assert asyncio.run(app.state.app_settings_store.password_hash()) is None


def test_s03_setup_sets_the_password_signs_in_and_goes_to_the_next_steps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, _svc, token = _app(monkeypatch)
    c = TestClient(app)
    r = c.post(
        "/setup", data={"token": token, "password": GOOD, "confirm": GOOD}, follow_redirects=False
    )
    assert r.status_code == 303 and r.headers["location"] == "/settings/next-steps"
    assert "notesmcp_session" in (r.headers.get("set-cookie") or "")
    steps = c.get("/settings/next-steps")
    assert steps.status_code == 200 and "data-reach-first" in steps.text
    assert "/static/reach.js" in steps.text
    # Its own focused screen like sign-in: no app sidebar, and the step counter on step 2.
    assert 'id="side"' not in steps.text and 'class="setup-steps"' in steps.text
    # the master key no longer signs in; the password does
    other = TestClient(app)
    assert other.post("/settings/login", data={"passphrase": _TEST_PASSPHRASE}).status_code == 401
    assert (
        other.post("/settings/login", data={"passphrase": GOOD}, follow_redirects=False).status_code
        == 303
    )


def test_s03_setup_is_one_time(monkeypatch: pytest.MonkeyPatch) -> None:
    app, _, token = _app(monkeypatch)
    c = TestClient(app)
    c.post("/setup", data={"token": token, "password": GOOD, "confirm": GOOD})
    again = c.get(f"/setup?token={token}", follow_redirects=False)
    assert again.status_code == 303 and again.headers["location"] == "/settings/login"
    taken = c.post(
        "/setup",
        data={"token": token, "password": "another-one-123", "confirm": "another-one-123"},
        follow_redirects=False,
    )
    assert taken.status_code == 303


def test_s04_every_app_gets_its_own_token(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _app(monkeypatch)[2] != _app(monkeypatch)[2]


def test_s05_the_startup_log_names_ready_sources_and_those_that_need_setup(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.bootstrap import build_service
    from notesmcp.config import Settings

    monkeypatch.setenv("NOTESMCP_SOURCES", "local,github")
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", ":memory:")
    with caplog.at_level(logging.INFO, logger="notesmcp.bootstrap"):
        service, _ = asyncio.run(build_service(Settings()))
    record = next(r for r in caplog.records if r.getMessage() == "opened aggregator")
    assert record.sources == ["local"] and record.needs_setup == ["github"]  # type: ignore[attr-defined]
    asyncio.run(service.cache.close())


@pytest.mark.parametrize(
    ("gate", "expected"), [("signed-in", True), ("this-computer", False), (None, True)]
)
def test_c7_setup_records_who_can_open_notesmcp(
    monkeypatch: pytest.MonkeyPatch, gate: str | None, expected: bool
) -> None:
    app, _svc, token = _app(monkeypatch)
    body = {"token": token, "password": GOOD, "confirm": GOOD}
    if gate:
        body["gate"] = gate
    TestClient(app).post("/setup", data=body)
    snapshot = asyncio.run(app.state.app_settings_store.snapshot())
    assert snapshot.require_master_key_for_dashboard is expected


def test_c7_the_setup_page_offers_the_choice_with_the_safe_one_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, _svc, token = _app(monkeypatch)
    page = TestClient(app).get(f"/setup?token={token}").text
    assert page.index("Only people who are signed in") < page.index("Anyone on this computer")
    assert 'value="signed-in" checked' in page


def test_c7_setup_refuses_when_there_is_no_master_key_to_sign_with(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, _svc, token = _app(monkeypatch)
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    app.state.master_key = None
    r = TestClient(app).post("/setup", data={"token": token, "password": GOOD, "confirm": GOOD})
    assert r.status_code == 500 and "no master key" in r.text
    assert asyncio.run(app.state.app_settings_store.password_hash()) is None


def test_the_next_steps_need_a_session(monkeypatch: pytest.MonkeyPatch) -> None:
    app, _svc, _token = _app(monkeypatch)
    r = TestClient(app).get("/settings/next-steps", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/settings/login")


@pytest.mark.parametrize("gate", ["signed-in", "this-computer"])
def test_c7_a_refused_setup_keeps_the_gate_chosen_and_ties_the_error_to_the_fields(
    monkeypatch: pytest.MonkeyPatch, gate: str
) -> None:
    app, _svc, token = _app(monkeypatch)
    page = TestClient(app).post(
        "/setup",
        data={"token": token, "password": GOOD, "confirm": "different-pass-9", "gate": gate},
    )
    assert page.status_code == 400
    assert f'value="{gate}" checked' in page.text
    assert page.text.count(" checked") == 1
    assert 'id="setup-err"' in page.text
    assert page.text.count('aria-invalid="true" aria-describedby="setup-err"') == 2


def test_s03_setup_hashes_the_password_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # scrypt takes about half a second; on the loop it stalled every request and stream.
    from notesmcp.web.pages import setup

    app, _svc, token = _app(monkeypatch)
    on_loop: list[bool] = []
    real = setup.check_new_password

    def watched(**kwargs: object) -> str:
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return real(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(setup, "check_new_password", watched)
    c = TestClient(app)
    c.post("/setup", data={"token": token, "password": GOOD, "confirm": GOOD})
    assert on_loop == [False]
