"""The Running agents section of the Agents page, driven in a browser with a fake runtime."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from veloce import LiveServer  # noqa: E402

from notesmcp.agent_sessions.supervisor import Supervisor  # noqa: E402
from notesmcp.services import agent_sessions as sessions_service  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from notesmcp.web.state import wake_registry  # noqa: E402
from tests.agent_sessions.fake_runtime import FakeRuntime, Script  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402
from tests.web.conftest import _build_aggregator  # noqa: E402

pytestmark = pytest.mark.e2e
H = {"X-Requested-With": "NotesMCP"}


@dataclass
class Live:
    base_url: str
    folder: Path


@pytest.fixture
async def live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Live]:
    # Claude Code "installed" (the fake runtime stands in for it), Codex missing.
    monkeypatch.setattr(
        sessions_service, "find_runtime_program", lambda r: None if r == "codex" else f"/bin/{r}"
    )
    svc = await _build_aggregator(master_key="agent-sessions-e2e-key")
    app = create_app(service=svc)
    wake = wake_registry(app)
    assert wake is not None
    script = Script()
    sup = Supervisor(
        svc,
        wake=wake,
        mcp_url="http://127.0.0.1:1/mcp",
        state_root=tmp_path / "agents",
        runtimes={"claude": lambda cfg: FakeRuntime(cfg, script)},
    )
    app.state.agent_supervisor = sup
    await sup.start()
    folder = tmp_path / "work"
    folder.mkdir()
    try:
        async with LiveServer(app) as server:
            yield Live(f"http://{server.authority}", folder)
    finally:
        await sup.stop()


def _create_answer_stop(live: Live) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{live.base_url}/agents")
        section = page.locator("#agent-sessions")
        expect(section.get_by_text("No agents run here yet")).to_be_visible()
        section.get_by_role("button", name="New agent").click()
        dialog = page.locator("#agent-session-dialog")
        out["codex_disabled"] = dialog.locator("option[value=codex]").is_disabled()
        out["codex_reason"] = dialog.inner_text()
        dialog.get_by_label("Name").fill("Planner")
        dialog.get_by_label("Runtime").select_option("claude")
        dialog.get_by_label("Working folder").fill(str(live.folder))
        dialog.get_by_role("button", name="Create agent").click()
        row = section.locator("[data-agent]", has_text="Planner")
        expect(row).to_contain_text("Waiting for messages")
        out["toast_created"] = page.locator(".toast-stack").inner_text()
        prefix = row.get_attribute("data-prefix")
        sent = page.request.post(
            f"{live.base_url}/api/v1/agents/send",
            data={"to_prefix": prefix, "body": "status?"},
            headers=H,
        )
        assert sent.status == 201, sent.text()
        row.get_by_role("button", name="Turns").click()
        turns = section.locator("[data-turns]")
        expect(turns).to_contain_text("status?")
        expect(turns).to_contain_text("Answered in")
        row.get_by_role("button", name="Stop").click()
        expect(row).to_contain_text("Stopped")
        out["toast_stopped"] = page.locator(".toast-stack").inner_text()
        row.get_by_role("button", name="More actions for Planner").click()
        page.get_by_role("menuitem", name="Delete").click()
        confirm = page.locator("#agent-session-dialog")
        out["confirm"] = confirm.inner_text()
        confirm.get_by_role("button", name="Delete agent").click()
        expect(section.get_by_text("No agents run here yet")).to_be_visible()
        out["errors"] = errors
        browser.close()
    return out


async def test_create_answer_stop_and_delete(live: Live) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _create_answer_stop(live))
    assert out["errors"] == []
    assert out["codex_disabled"] is True
    assert "Codex (codex) is not installed on this computer" in out["codex_reason"]
    assert "Created: Planner" in out["toast_created"]
    assert "Stopped: Planner" in out["toast_stopped"]
    assert "Delete Planner?" in out["confirm"]
    assert "cannot be undone" in out["confirm"]


def _remote_view(live: Live) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()

        def as_remote(route: Any) -> None:
            answer = route.fetch()
            body = answer.json()
            body["can_manage"] = False
            route.fulfill(response=answer, body=json.dumps(body))

        page.route("**/api/v1/agent-sessions", as_remote)
        page.goto(f"{live.base_url}/agents")
        section = page.locator("#agent-sessions")
        expect(section.get_by_text("Create agents on the server's computer.")).to_be_visible()
        out = {"new_buttons": section.get_by_role("button", name="New agent").count()}
        browser.close()
    return out


async def test_another_device_is_told_where_to_create(live: Live) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _remote_view(live))
    assert out == {"new_buttons": 0}
