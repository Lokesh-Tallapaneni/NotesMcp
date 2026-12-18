"""App updates over HTTP: status for every page's chip, check now, install (packaged builds)."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from veloce import TestClient

from notesmcp import __version__
from notesmcp.core.updates import UpdateStatus
from notesmcp.credentials.master_key import default_config_dir
from notesmcp.security import api_keys as ak
from notesmcp.security.public_listener import mark_remote

API = "/api/v1/settings/update"


@dataclass
class _Channel:
    found: UpdateStatus
    applied: list[str] = field(default_factory=list)
    uninstalls: list[bool] = field(default_factory=list)
    checks: int = 0
    current: UpdateStatus = field(default_factory=lambda: UpdateStatus(current="1.2.0"))

    def status(self) -> UpdateStatus:
        return self.current

    async def check(self) -> UpdateStatus:
        self.checks += 1
        self.current = self.found
        return self.current

    async def apply(self) -> None:
        self.applied.append(self.current.version or "")

    async def tick(self, now: datetime) -> None:
        return None


def _ready() -> UpdateStatus:
    return UpdateStatus(
        current="1.2.0", checked_at=datetime.now(UTC), version="1.3.0", downloaded=True
    )


def _with_channel(client: TestClient, channel: _Channel) -> None:
    client.app.state.service.updates = channel


def test_from_source_the_status_says_not_packaged(authed_client: TestClient) -> None:
    body = authed_client.get(API).json()
    assert body == {
        "packaged": False,
        "current": __version__,
        "version": None,
        "downloaded": False,
        "refused": None,
        "error": None,
        "checked_at": None,
        "can_uninstall": False,
        "can_delete_data": False,
    }
    refused = authed_client.post(f"{API}/check", json={})
    assert refused.status_code == 409
    assert refused.json()["details"]["reason"] == "not_packaged"


def test_check_now_finds_and_install_hands_over(authed_client: TestClient) -> None:
    channel = _Channel(found=_ready())
    _with_channel(authed_client, channel)
    assert authed_client.get(API).json()["version"] is None
    body = authed_client.post(f"{API}/check", json={}).json()
    assert (body["packaged"], body["version"], body["downloaded"]) == (True, "1.3.0", True)
    assert authed_client.post(f"{API}/install", json={}).status_code == 202
    deadline = time.monotonic() + 3
    while not channel.applied and time.monotonic() < deadline:
        authed_client.get(API)
        time.sleep(0.05)
    assert channel.applied == ["1.3.0"]


def test_a_refused_download_cannot_be_installed(authed_client: TestClient) -> None:
    refused = UpdateStatus(
        current="1.2.0",
        checked_at=datetime.now(UTC),
        version="1.3.0",
        refused="NotesMCP-1.3.0-full.nupkg differs from the signed release manifest",
    )
    channel = _Channel(found=refused)
    _with_channel(authed_client, channel)
    body = authed_client.post(f"{API}/check", json={}).json()
    assert body["refused"].endswith("differs from the signed release manifest")
    answer = authed_client.post(f"{API}/install", json={})
    assert answer.status_code == 409 and answer.json()["details"]["reason"] == "no_update"
    assert channel.applied == []


def test_installing_needs_the_signed_in_person(client: TestClient) -> None:
    """No session and no admin key: the settings gate refuses before anything is installed."""
    channel = _Channel(found=_ready())
    _with_channel(client, channel)
    client.post(f"{API}/check", json={})
    answer = client.post(f"{API}/install", json={}, headers={"Origin": "http://evil.example"})
    assert answer.status_code in (401, 403)
    assert channel.applied == []


def test_the_shell_shows_a_ready_update(authed_client: TestClient) -> None:
    _with_channel(authed_client, _Channel(found=_ready(), current=_ready()))
    page = authed_client.get("/today").text
    assert 'id="update-chip"' in page and "Update 1.3.0 ready" in page


def test_no_chip_while_nothing_is_ready(authed_client: TestClient) -> None:
    _with_channel(authed_client, _Channel(found=_ready()))
    assert 'id="update-chip"' not in authed_client.get("/today").text


def _desktop_uninstall(client: TestClient) -> list[bool]:
    calls: list[bool] = []
    client.app.state.desktop_uninstall = calls.append
    return calls


def _wait_for(calls: list[bool]) -> None:
    deadline = time.monotonic() + 3
    while not calls and time.monotonic() < deadline:
        time.sleep(0.05)


def test_uninstall_is_part_of_the_desktop_app(authed_client: TestClient) -> None:
    answer = authed_client.post("/api/v1/settings/uninstall", json={})
    assert answer.status_code == 404


def test_uninstall_keeping_the_data_needs_no_count(authed_client: TestClient) -> None:
    calls = _desktop_uninstall(authed_client)
    assert authed_client.get(API).json()["can_uninstall"] is True
    answer = authed_client.post("/api/v1/settings/uninstall", json={"delete_data": False})
    assert answer.status_code == 202
    _wait_for(calls)
    assert calls == [False]


def test_deleting_the_data_needs_the_typed_count_of_local_items(
    authed_client: TestClient,
) -> None:
    calls = _desktop_uninstall(authed_client)
    for title in ("Pay rent", "Call Sam"):
        assert authed_client.post("/api/v1/items", json={"title": title}).status_code == 201
    asked = authed_client.post("/api/v1/settings/uninstall", json={"delete_data": True})
    assert asked.status_code == 409
    body = asked.json()
    assert body["code"] == "confirm_required" and body["details"]["items"] == 2
    settings = authed_client.app.state.service.settings
    # The dialog names the folders files are deleted from (attachments sit beside the database).
    assert body["details"]["folders"] == [
        str(settings.sqlite_path.parent),
        str(default_config_dir()),
    ]
    wrong = authed_client.post(
        "/api/v1/settings/uninstall", json={"delete_data": True, "confirm": 3}
    )
    assert wrong.status_code == 409 and calls == []
    right = authed_client.post(
        "/api/v1/settings/uninstall", json={"delete_data": True, "confirm": 2}
    )
    assert right.status_code == 202
    _wait_for(calls)
    assert calls == [True]


def test_only_a_person_at_this_computer_can_delete_the_data(authed_client: TestClient) -> None:
    calls = _desktop_uninstall(authed_client)
    assert authed_client.post("/api/v1/items", json={"title": "Pay rent"}).status_code == 201
    phone = TestClient(mark_remote(authed_client.app, scheme="https"))
    token = asyncio.run(
        ak.mint(authed_client.app.state.service.cache, label="phone", scope="admin", kind="person")
    ).token
    headers = {"X-Requested-With": "NotesMCP", "Authorization": f"Bearer {token}"}
    status = phone.get(API, headers=headers).json()
    assert (status["can_uninstall"], status["can_delete_data"]) == (True, False)
    assert authed_client.get(API).json()["can_delete_data"] is True
    answer = phone.post(
        "/api/v1/settings/uninstall",
        json={"delete_data": True, "confirm": 1},
        headers={"X-Requested-With": "NotesMCP", "Authorization": f"Bearer {token}"},
    )
    assert (answer.status_code, answer.json()["code"]) == (403, "local_only")
    time.sleep(0.3)
    assert calls == []
