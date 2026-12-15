"""C17: a tool or phone that already uses a key keeps it; Replace and Another make a new one."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from veloce import TestClient

from notesmcp.services import connect_phone as cp

AI = "/api/v1/settings/connect-ai"
PHONE = "/api/v1/settings/connect-phone"
HOST = {"Host": "127.0.0.1:8765"}


def _found(addresses: list[str]) -> Callable[[], Awaitable[list[str]]]:
    async def local_addresses() -> list[str]:
        return addresses

    return local_addresses


def _live(client: TestClient, label_part: str) -> list[str]:
    keys = client.get("/api/v1/settings/api-keys").json()["items"]
    return [k["prefix"] for k in keys if label_part in k["label"] and not k["revoked_at"]]


def _use(client: TestClient, token: str) -> int:
    fresh = TestClient(client.app)
    return fresh.get("/api/ui/nav/counts", headers={"Authorization": f"Bearer {token}"}).status_code


def _ai_token(body: dict[str, Any]) -> str:
    return str(body["text"]).split("Bearer ")[1].rstrip('"')


def test_a_tool_whose_key_is_in_use_keeps_it(authed_client: TestClient) -> None:
    first = authed_client.post(AI, json={"client": "claude-code"}).json()
    assert _use(authed_client, _ai_token(first)) == 200
    again = authed_client.post(AI, json={"client": "claude-code"}).json()
    assert again["text"] is None and again["key_prefix"] is None
    assert again["kept"]["prefix"] == first["key_prefix"]
    assert again["kept"]["last_used_at"]
    assert "already has a key" in again["note"]
    assert _live(authed_client, "Claude Code") == [first["key_prefix"]]


def test_an_unused_key_from_an_earlier_press_is_replaced(authed_client: TestClient) -> None:
    first = authed_client.post(AI, json={"client": "cursor"}).json()
    second = authed_client.post(AI, json={"client": "cursor"}).json()
    assert second["kept"] is None and second["key_prefix"] != first["key_prefix"]
    assert _live(authed_client, "Cursor") == [second["key_prefix"]]


def _replace(client: TestClient, prefix: str, **body: Any) -> Any:
    return client.post(
        AI, json={"client": "claude-code", "existing": "replace", "replaces": prefix, **body}
    )


def test_the_old_key_works_until_the_new_one_is_first_used(authed_client: TestClient) -> None:
    # The setup text may never reach the person: until the tool connects with the new key, the
    # old one keeps it working.
    first = authed_client.post(AI, json={"client": "claude-code"}).json()
    old = _ai_token(first)
    assert _use(authed_client, old) == 200
    new = _replace(authed_client, first["key_prefix"]).json()
    assert new["kept"] is None and new["key_prefix"] != first["key_prefix"]
    assert "stops working once" in new["note"]
    assert _use(authed_client, old) == 200
    assert _use(authed_client, _ai_token(new)) == 200
    assert _use(authed_client, old) == 401
    assert _live(authed_client, "Claude Code") == [new["key_prefix"]]


def test_replace_must_name_the_key_it_replaces(authed_client: TestClient) -> None:
    first = authed_client.post(AI, json={"client": "claude-code"}).json()
    _use(authed_client, _ai_token(first))
    answer = authed_client.post(AI, json={"client": "claude-code", "existing": "replace"})
    assert answer.status_code == 422
    assert _live(authed_client, "Claude Code") == [first["key_prefix"]]


def test_replacing_a_key_that_is_no_longer_this_tools_is_refused(authed_client: TestClient) -> None:
    cursor = authed_client.post(AI, json={"client": "cursor"}).json()
    code = authed_client.post(AI, json={"client": "claude-code"}).json()
    _use(authed_client, _ai_token(code))
    answer = _replace(authed_client, cursor["key_prefix"])
    assert answer.status_code == 409
    assert _live(authed_client, "Claude Code") == [code["key_prefix"]]
    assert _live(authed_client, "Cursor") == [cursor["key_prefix"]]


def test_pressing_replace_twice_leaves_one_new_key(authed_client: TestClient) -> None:
    first = authed_client.post(AI, json={"client": "claude-code"}).json()
    _use(authed_client, _ai_token(first))
    _replace(authed_client, first["key_prefix"])
    second = _replace(authed_client, first["key_prefix"]).json()
    assert sorted(_live(authed_client, "Claude Code")) == sorted(
        [first["key_prefix"], second["key_prefix"]]
    )


def test_other_tools_keep_their_own_keys(authed_client: TestClient) -> None:
    code = authed_client.post(AI, json={"client": "claude-code"}).json()
    _use(authed_client, _ai_token(code))
    cursor = authed_client.post(AI, json={"client": "cursor"}).json()
    _use(authed_client, _ai_token(cursor))
    new = authed_client.post(
        AI, json={"client": "cursor", "existing": "replace", "replaces": cursor["key_prefix"]}
    ).json()
    _use(authed_client, _ai_token(new))
    assert _live(authed_client, "Claude Code") == [code["key_prefix"]]


@pytest.mark.parametrize("existing", ["again", 3])
def test_an_unknown_choice_is_refused(authed_client: TestClient, existing: object) -> None:
    answer = authed_client.post(AI, json={"client": "cursor", "existing": existing})
    assert answer.status_code == 422
    assert authed_client.get("/api/v1/settings/api-keys").json()["items"] == []


@pytest.fixture
def phone(authed_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(cp, "local_addresses", _found(["192.0.2.55"]))
    authed_client.app.state.settings.web_host = "0.0.0.0"
    return authed_client


def _phone_token(body: dict[str, Any]) -> str:
    return parse_qs(urlsplit(body["link"]).query)["key"][0]


def test_a_phone_key_in_use_is_kept_and_no_code_is_shown(phone: TestClient) -> None:
    first = phone.post(PHONE, json={}, headers=HOST).json()
    assert _use(phone, _phone_token(first)) == 200
    again = phone.post(PHONE, json={}, headers=HOST).json()
    assert again["reachable"] is True and again["link"] is None and again["qr_svg"] is None
    assert again["kept"]["prefix"] == first["key_prefix"] and again["key_prefix"] is None
    assert _live(phone, cp.PHONE_LABEL) == [first["key_prefix"]]


def test_another_phone_gets_its_own_key_and_the_first_keeps_working(phone: TestClient) -> None:
    first = phone.post(PHONE, json={}, headers=HOST).json()
    _use(phone, _phone_token(first))
    other = phone.post(PHONE, json={"existing": "another"}, headers=HOST).json()
    assert other["link"] and other["kept"] is None
    assert sorted(_live(phone, cp.PHONE_LABEL)) == sorted(
        [first["key_prefix"], other["key_prefix"]]
    )
    assert _use(phone, _phone_token(first)) == 200


def test_replacing_one_phones_key_leaves_the_other_phone_working(phone: TestClient) -> None:
    first = phone.post(PHONE, json={}, headers=HOST).json()
    _use(phone, _phone_token(first))
    second = phone.post(PHONE, json={"existing": "another"}, headers=HOST).json()
    _use(phone, _phone_token(second))
    body = {"existing": "replace", "replaces": first["key_prefix"]}
    new = phone.post(PHONE, json=body, headers=HOST).json()
    assert _use(phone, _phone_token(first)) == 200
    assert _use(phone, _phone_token(new)) == 200
    assert _use(phone, _phone_token(first)) == 401
    assert _use(phone, _phone_token(second)) == 200
    assert sorted(_live(phone, cp.PHONE_LABEL)) == sorted([second["key_prefix"], new["key_prefix"]])
