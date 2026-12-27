"""The automation routes of the Settings page: a person's admin key only, secrets never answered."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.security import api_keys as ak
from notesmcp.services.automation_delivery import deliver_due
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


def _agent_automation(c: TestClient) -> str:
    """An automation that asks a (stopped) agent and is on, with one matching item queued."""
    svc = c.app.state.service

    async def add() -> None:
        minted = await ak.mint(svc.cache, label="Triage bot", scope="write", kind="agent")
        await svc.cache.agents.add_managed_agent(
            agent_id="ag1", name="Triage bot", runtime="claude", workdir="w",
            permission_mode="ask", key_prefix=minted.prefix, settings={},
        )  # fmt: skip

    asyncio.run(add())
    body = {"name": "Triage", "events": ["item.created"], "message": "See {{ item.title }}",
            "agent": {"agent_id": "ag1", "per_hour": 5}, "enabled": True}  # fmt: skip
    made = c.post("/api/v1/automations", json=body)
    assert made.status_code == 201, made.text
    view = made.json()
    assert view["channel_id"] is None and view["agent"]["start"] == "ask"
    c.post("/api/v1/items", json={"title": "Login fails"})
    asyncio.run(deliver_due(svc, svc.clock()))
    return str(view["id"])


def test_runs_wait_for_the_person_and_skip_answers_once(
    authed_client_unlocked: TestClient,  # noqa: F811
) -> None:
    c = authed_client_unlocked
    automation = _agent_automation(c)
    (group,) = c.get("/api/ui/agent-runs/view").json()["groups"]
    (run,) = group["runs"]
    assert (group["name"], group["waiting"], run["status_text"]) == ("Triage", 1, "Waits for you")
    page = c.get(f"/api/ui/agent-runs/{run['id']}/view").json()
    assert page["prompt"] == "See Login fails" and page["expires_at"]
    assert c.get("/api/ui/nav/counts").json()["agents"] == 1
    skipped = c.post(f"/api/v1/agent-runs/{run['id']}/skip", json={})
    assert skipped.status_code == 200, skipped.text
    assert skipped.json()["run"]["status_text"] == "Skipped by you"
    assert c.post(f"/api/v1/agent-runs/{run['id']}/start", json={}).status_code == 409
    assert c.post(f"/api/v1/agent-runs/{run['id']}/again", json={}).status_code == 409
    found = c.get(f"/api/ui/automations/{automation}/view").json()
    assert (found["skipped"], found["waiting"], len(found["days"])) == (1, 0, 14)
    assert c.get("/api/ui/agent-runs/nope/view").status_code == 404
    assert c.get("/api/ui/automations/nope/view").status_code == 404


def test_an_agents_admin_key_sees_no_runs_and_starts_none(
    authed_client_unlocked: TestClient,  # noqa: F811
) -> None:
    c = authed_client_unlocked
    automation = _agent_automation(c)
    run = c.get("/api/ui/agent-runs/view").json()["groups"][0]["runs"][0]["id"]
    agent = _agent_headers(c)
    for method, url in (
        ("GET", "/api/ui/agent-runs/view"),
        ("GET", f"/api/ui/agent-runs/{run}/view"),
        ("GET", f"/api/ui/automations/{automation}/view"),
        ("POST", f"/api/v1/agent-runs/{run}/start"),
        ("POST", f"/api/v1/agent-runs/{run}/skip"),
        ("POST", f"/api/v1/agent-runs/{run}/again"),
    ):
        assert c.request(method, url, headers=agent).status_code == 403, url


def test_the_try_out_answers_every_day_and_the_busiest_hour(
    authed_client_unlocked: TestClient,  # noqa: F811
) -> None:
    c = authed_client_unlocked
    automation = _agent_automation(c)
    tried = c.post(
        "/api/v1/automations/try", json={"mode": "backtest", "automation_id": automation}
    ).json()
    assert (tried["matched"], tried["busiest"], len(tried["per_day"])) == (1, 1, 7)
    assert tried["samples"][0]["subject"]["title"].endswith("Login fails")
