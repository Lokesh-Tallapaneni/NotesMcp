"""Who can reach this NotesMCP: this computer, the home network or the internet."""

from __future__ import annotations

import time
import tomllib
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.desktop import caddy
from notesmcp.services import connect_phone, reach

API = "/api/v1/settings/reach"


@pytest.fixture
def config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config_toml: None) -> Path:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("NOTESMCP_WEB_HOST", raising=False)
    return tmp_path


def _saved(config_dir: Path) -> dict[str, object]:
    return tomllib.loads((config_dir / "config.toml").read_text(encoding="utf-8"))


def _addresses(found: list[str]) -> Callable[[], Awaitable[list[str]]]:
    async def local_addresses() -> list[str]:
        return found

    return local_addresses


def _unused_phone_keys(client: TestClient) -> list[dict[str, object]]:
    keys = client.get("/api/v1/api-keys").json()["items"]
    return [
        k
        for k in keys
        if k["label"] == connect_phone.PHONE_LABEL and not k["last_used_at"] and not k["revoked_at"]
    ]


def test_this_computer_only_is_the_default(authed_client: TestClient, config_dir: Path) -> None:
    body = authed_client.get(API).json()
    assert body["mode"] == "local" and body["restart_needed"] is False
    assert body["start_at_sign_in"] is None, "only the desktop app starts at sign-in"


def test_home_mode_listens_on_the_network_and_keeps_one_phone_key(
    authed_client: TestClient, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(connect_phone, "local_addresses", _addresses(["192.168.1.20"]))
    first = authed_client.put(API, json={"mode": "home"}).json()
    again = authed_client.put(API, json={"mode": "home"}).json()
    assert _saved(config_dir)["web_host"] == "0.0.0.0"
    assert _saved(config_dir)["access_mode"] == "home"
    phone = again["phone"]
    assert phone["address"] == "http://192.168.1.20:8765"
    assert phone["link"].startswith("notesmcp://connect?") and phone["qr_svg"].startswith("<svg")
    # The page draws it at 180 px: without a viewBox the edge was cut off.
    assert "viewBox=" in phone["qr_svg"]
    assert first["phone"]["key_prefix"] != phone["key_prefix"]
    assert [k["prefix"] for k in _unused_phone_keys(authed_client)] == [phone["key_prefix"]]
    assert again["restart_needed"] is True, "the running server still listens on 127.0.0.1"


def test_home_mode_without_a_network_says_so(
    authed_client: TestClient, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(connect_phone, "local_addresses", _addresses([]))
    body = authed_client.put(API, json={"mode": "home"}).json()
    assert body["phone"] is None
    assert "no network" in body["note"].lower()


def test_this_computer_only_makes_no_key(authed_client: TestClient, config_dir: Path) -> None:
    body = authed_client.put(API, json={"mode": "local"}).json()
    assert body["phone"] is None and _unused_phone_keys(authed_client) == []
    assert _saved(config_dir)["web_host"] == "127.0.0.1"


@pytest.mark.parametrize("url", ["http://notes.example.com", "notes.example.com", ""])
def test_internet_mode_needs_an_https_address(
    authed_client: TestClient, config_dir: Path, url: str
) -> None:
    answer = authed_client.put(API, json={"mode": "internet", "via": "tunnel", "public_url": url})
    assert answer.status_code == 422
    assert answer.json()["details"]["field"] == "public_url"
    assert not (config_dir / "config.toml").exists(), "nothing is saved from a refused choice"


def test_internet_mode_keeps_the_main_port_on_this_computer(
    authed_client: TestClient, config_dir: Path
) -> None:
    body = authed_client.put(
        API,
        json={"mode": "internet", "via": "tunnel", "public_url": "https://notes.example.com/"},
    ).json()
    saved = _saved(config_dir)
    assert saved["web_host"] == "127.0.0.1" and saved["access_mode"] == "internet"
    assert saved["public_url"] == "https://notes.example.com" and saved["internet_via"] == "tunnel"
    assert body["public_port"] == 8766 and body["phone"] is None


def test_a_host_set_in_the_environment_is_not_overwritten(
    authed_client: TestClient, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_WEB_HOST", "0.0.0.0")
    assert authed_client.get(API).json()["locked_by"] == "NOTESMCP_WEB_HOST"
    answer = authed_client.put(API, json={"mode": "local"})
    assert answer.status_code == 422 and "NOTESMCP_WEB_HOST" in answer.json()["message"]


@pytest.mark.parametrize(
    ("platform", "is_root", "service", "options"),
    [
        ("win32", False, None, ["domain", "tunnel"]),
        ("linux", True, None, ["domain", "tunnel"]),
        ("linux", False, None, ["tunnel"]),
        # The system service runs as its own user and may open ports 80 and 443.
        ("linux", False, "system", ["domain", "tunnel"]),
    ],
)
def test_own_domain_needs_ports_80_and_443(
    monkeypatch: pytest.MonkeyPatch,
    platform: str,
    is_root: bool,
    service: str | None,
    options: list[str],
) -> None:
    if service is None:
        monkeypatch.delenv("NOTESMCP_SERVICE", raising=False)
    else:
        monkeypatch.setenv("NOTESMCP_SERVICE", service)
    assert reach.internet_options(platform=platform, is_root=is_root) == options


def test_the_own_domain_is_refused_where_it_cannot_listen(
    authed_client: TestClient, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reach, "internet_options", lambda **_: ["tunnel"])
    answer = authed_client.put(
        API, json={"mode": "internet", "via": "domain", "public_url": "https://notes.example.com"}
    )
    assert answer.status_code == 422 and answer.json()["details"]["field"] == "via"


def test_restart_is_refused_outside_the_desktop_app(authed_client: TestClient) -> None:
    answer = authed_client.post("/api/v1/settings/restart", json={})
    assert answer.status_code == 409
    assert "restart" in answer.json()["message"].lower()


def test_the_desktop_app_restarts_and_sets_start_at_sign_in(
    authed_client: TestClient, config_dir: Path
) -> None:
    calls: list[object] = []
    state = authed_client.app.state
    state.desktop_restart = lambda: calls.append("restart")
    state.desktop_autostart = lambda: bool(calls.count("on") > calls.count("off"))
    state.desktop_set_autostart = lambda on: calls.append("on" if on else "off")
    assert authed_client.post("/api/v1/settings/restart", json={}).status_code == 202
    assert authed_client.put(
        "/api/v1/settings/start-at-sign-in", json={"enabled": True}
    ).json() == {"enabled": True}
    assert authed_client.get(API).json()["start_at_sign_in"] is True
    for _ in range(50):  # the restart runs on its own thread, just after the answer
        if "restart" in calls:
            break
        time.sleep(0.05)
    assert sorted(calls) == ["on", "restart"]


def test_start_at_sign_in_is_only_for_the_desktop_app(authed_client: TestClient) -> None:
    answer = authed_client.put("/api/v1/settings/start-at-sign-in", json={"enabled": True})
    assert answer.status_code == 404


def test_reach_needs_a_settings_session(client: TestClient) -> None:
    assert client.get(API).status_code == 401


DOMAIN = {"mode": "internet", "via": "domain", "public_url": "https://notes.example.com"}


@pytest.fixture
def domain_here(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """An own domain is possible here, the name resolves, and Caddy is fetched (recorded)."""
    fetched: list[Path] = []
    monkeypatch.setattr(reach, "internet_options", lambda **_: ["domain", "tunnel"])
    monkeypatch.setattr(reach, "_resolve", lambda host: None)

    def ensure(dest: Path, *, info: object) -> Path:
        fetched.append(dest)
        return dest / "caddy"

    monkeypatch.setattr(caddy, "ensure_caddy", ensure)
    return fetched


def test_an_own_domain_fetches_caddy_when_it_is_chosen(
    authed_client: TestClient, config_dir: Path, domain_here: list[Path]
) -> None:
    answer = authed_client.put(API, json=DOMAIN)
    assert answer.status_code == 200, answer.text
    assert _saved(config_dir)["internet_via"] == "domain"
    assert len(domain_here) == 1 and domain_here[0].name == "caddy"


def test_a_domain_that_does_not_resolve_is_not_saved(
    authed_client: TestClient,
    config_dir: Path,
    domain_here: list[Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def nowhere(host: str) -> None:
        raise OSError("Name or service not known")

    monkeypatch.setattr(reach, "_resolve", nowhere)
    answer = authed_client.put(API, json=DOMAIN)
    assert answer.status_code == 422
    assert answer.json()["details"] == {
        "field": "public_url",
        "reason": "notes.example.com does not resolve yet; point its DNS at this computer "
        "and try again",
    }
    assert domain_here == [] and not (config_dir / "config.toml").exists()


def test_caddy_that_cannot_be_fetched_is_said_and_nothing_is_saved(
    authed_client: TestClient,
    config_dir: Path,
    domain_here: list[Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp.core.errors import ReleaseVerificationError

    def refused(dest: Path, *, info: object) -> Path:
        raise ReleaseVerificationError("`caddy-win.zip` differs from the signed release manifest")

    monkeypatch.setattr(caddy, "ensure_caddy", refused)
    answer = authed_client.put(API, json=DOMAIN)
    assert answer.status_code == 422 and answer.json()["details"]["field"] == "via"
    assert "HTTPS could not be set up" in answer.json()["details"]["reason"]
    assert not (config_dir / "config.toml").exists()


def test_settings_says_why_https_is_not_running(
    authed_client: TestClient, config_dir: Path
) -> None:
    assert authed_client.get(API).json()["https_problem"] is None
    authed_client.app.state.https_problem = "HTTPS could not start: no Caddy"
    assert authed_client.get(API).json()["https_problem"] == "HTTPS could not start: no Caddy"
    del authed_client.app.state.https_problem
