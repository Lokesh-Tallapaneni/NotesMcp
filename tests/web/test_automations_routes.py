"""The automation routes of the Settings page: a person's admin key only, secrets never answered."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import authed_client_unlocked  # noqa: F401

URL = "http://127.0.0.1:8099/hook"


def _agent_headers(client: TestClient) -> dict[str, str]:
    cache = client.app.state.service.cache
    token = asyncio.run(ak.mint(cache, label="bot", scope="admin", kind="agent")).token
    return {"Authorization": f"Bearer {token}"}


def test_a_person_sets_up_a_channel_and_an_automation_and_turns_it_on(
    authed_client_unlocked: TestClient,  # noqa: F811
) -> None:
    c = authed_client_unlocked
    c.app.state.service.settings.webhooks_allow_private = True
    made = c.post(
        "/api/v1/automations/channels",
        json={"name": "Hook", "preset": "generic", "url": URL + "?k={{ secrets.k }}",
              "secrets": {"k": "very-secret"}},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    assert "very-secret" not in made.text and made.json()["channel"]["secrets"] == ["k"]
    channel_id = made.json()["channel"]["id"]
    listed = c.get("/api/v1/automations/channels").json()
    assert "very-secret" not in str(listed) and listed["presets"]
    draft = c.post(
        "/api/v1/automations",
        json={"name": "Done", "events": ["item.completed"], "message": "{{ item.title }}",
              "channel_id": channel_id},
    )  # fmt: skip
    assert draft.status_code == 201 and draft.json()["enabled"] is False
    url = f"/api/v1/automations/{draft.json()['id']}"
    # Turning on names the version reviewed.
    assert c.patch(url, json={"enabled": True}).status_code == 422
    on = c.patch(url, json={"enabled": True, "updated_at": draft.json()["updated_at"]})
    assert on.status_code == 200 and on.json()["enabled"] is True
    assert c.get(f"/api/v1/automations/{draft.json()['id']}/runs").json()["items"] == []


def test_an_agents_admin_key_cannot_touch_channels_or_turn_an_automation_on(
    authed_client_unlocked: TestClient,  # noqa: F811
) -> None:
    c = authed_client_unlocked
    agent = _agent_headers(c)
    assert c.get("/api/v1/automations/channels", headers=agent).status_code == 403
    created = c.post(
        "/api/v1/automations/channels",
        json={"name": "Mine", "preset": "generic", "url": URL},
        headers=agent,
    )
    assert created.status_code == 403
    assert (
        c.patch("/api/v1/automations/x", json={"enabled": True}, headers=agent).status_code == 403
    )
    assert c.get("/api/v1/automations/catalog", headers=agent).status_code == 200
