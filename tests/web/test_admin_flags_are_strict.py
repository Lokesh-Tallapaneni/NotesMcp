"""A true/false body field on a signed-in route refuses "yes", "1" and 1 (API-011)."""

from __future__ import annotations

from pathlib import Path

import pytest
from veloce import TestClient

from tests.web.conftest import authed_client  # noqa: F401

SRC = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "api"


def _desktop(client: TestClient) -> list[object]:
    calls: list[object] = []
    state = client.app.state
    state.desktop_uninstall = calls.append
    state.desktop_set_autostart = calls.append
    state.desktop_autostart = lambda: False
    return calls


@pytest.mark.parametrize("word", ["yes", "1", 1, "on"])
def test_uninstall_refuses_a_word_for_delete_data(
    authed_client: TestClient,  # noqa: F811
    word: object,
) -> None:
    calls = _desktop(authed_client)
    answer = authed_client.post("/api/v1/settings/uninstall", json={"delete_data": word})
    assert answer.status_code == 422, answer.text
    assert answer.json()["details"]["field"] == "delete_data"
    assert calls == []


@pytest.mark.parametrize("word", ["yes", "0", 0, "off"])
def test_start_at_sign_in_refuses_a_word_for_enabled(
    authed_client: TestClient,  # noqa: F811
    word: object,
) -> None:
    calls = _desktop(authed_client)
    answer = authed_client.put("/api/v1/settings/start-at-sign-in", json={"enabled": word})
    assert answer.status_code == 422, answer.text
    assert calls == []


def test_no_route_takes_a_plain_bool_from_the_body() -> None:
    # Flag (optional) or RequiredFlag is the one spelling: a StrictBool, so Veloce publishes it as
    # a boolean and refuses anything but a JSON true or false.
    found = [
        f"{path.name}:{n}"
        for path in sorted(SRC.glob("*.py"))
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "Annotated[bool, Body" in line or "Annotated[bool | None, Body" in line
    ]
    assert found == []
