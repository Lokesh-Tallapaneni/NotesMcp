"""Sibling projects never share a name, and an archived project can be restored."""

from __future__ import annotations

from typing import Any

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _post(client: TestClient, path: str, **body: Any):  # noqa: F811
    if path == "list":
        archived = "true" if body.get("include_archived") else "false"
        return client.get(f"/api/v1/projects?include_archived={archived}", headers=H)
    if path in {"create", "rename", "move", "archive"}:
        path, body = "manage", {"action": path, **body}
    return client.post(f"/api/v1/projects/{path}", json=body, headers=H)


def _project(client: TestClient, name: str, parent: str | None = None) -> str:  # noqa: F811
    r = _post(client, "create", name=name, parent_id=parent)
    assert r.status_code == 200, r.text
    return str(r.json()["id"])


def _conflict(r: Any, name: str) -> None:
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "conflict"
    assert r.json()["message"] == f"A project named {name} already exists here"


@pytest.mark.parametrize("again", ["Payments", "payments", "  PAYMENTS  "])
def test_a_second_sibling_with_the_same_name_is_refused(client, again: str) -> None:  # noqa: F811
    _project(client, "Payments")
    _conflict(_post(client, "create", name=again), "Payments")


def test_the_same_name_under_another_parent_is_allowed(client) -> None:  # noqa: F811
    team = _project(client, "Team")
    _project(client, "Payments")
    assert _post(client, "create", name="Payments", parent_id=team).status_code == 200


def test_an_archived_sibling_does_not_block_the_name(client) -> None:  # noqa: F811
    old = _project(client, "Payments")
    assert _post(client, "archive", project_id=old).status_code == 200
    assert _post(client, "create", name="Payments").status_code == 200


def test_rename_onto_a_sibling_name_is_refused_but_own_name_is_fine(client) -> None:  # noqa: F811
    _project(client, "Payments")
    other = _project(client, "Billing")
    _conflict(_post(client, "rename", project_id=other, name="PAYMENTS"), "Payments")
    assert _post(client, "rename", project_id=other, name="billing").status_code == 200


def test_move_into_a_parent_that_has_the_name_is_refused(client) -> None:  # noqa: F811
    team = _project(client, "Team")
    _project(client, "Payments", team)
    loose = _project(client, "Payments")
    _conflict(_post(client, "move", project_id=loose, parent_id=team), "Payments")


def test_the_mcp_manage_verb_follows_the_same_rule(client) -> None:  # noqa: F811
    _project(client, "Payments")
    _conflict(_post(client, "manage", action="create", name="payments"), "Payments")


def test_an_archived_project_is_restored_where_it_was(client) -> None:  # noqa: F811
    team = _project(client, "Team")
    pid = _project(client, "Payments", team)
    _post(client, "archive", project_id=pid)
    r = _post(client, "unarchive", project_id=pid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["archived"] is False and body["parent_id"] == team
    assert body["moved_to_root"] is False
    names = [p["name"] for p in _post(client, "list").json()["projects"]]
    assert "Payments" in names


def test_restoring_under_an_archived_parent_goes_to_the_top_level(client) -> None:  # noqa: F811
    team = _project(client, "Team")
    pid = _project(client, "Payments", team)
    _post(client, "archive", project_id=pid)
    _post(client, "archive", project_id=team)
    body = _post(client, "unarchive", project_id=pid).json()
    assert body["parent_id"] is None and body["moved_to_root"] is True
    team_row = next(
        p
        for p in _post(client, "list", include_archived=True).json()["projects"]
        if p["id"] == team
    )
    assert team_row["archived"] is True


def test_restoring_onto_a_taken_name_is_refused(client) -> None:  # noqa: F811
    old = _project(client, "Payments")
    _post(client, "archive", project_id=old)
    _project(client, "payments")
    _conflict(_post(client, "unarchive", project_id=old), "payments")


def test_restoring_an_active_project_changes_nothing(client) -> None:  # noqa: F811
    pid = _project(client, "Payments")
    body = _post(client, "unarchive", project_id=pid).json()
    assert body["archived"] is False and body["moved_to_root"] is False


def test_restoring_an_unknown_project_is_not_found(client) -> None:  # noqa: F811
    assert _post(client, "unarchive", project_id="nope").status_code == 404


def test_the_projects_page_restores_with_undo_and_shows_refusals_inline() -> None:
    from pathlib import Path

    admin = (
        Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static" / "admin.js"
    ).read_text(encoding="utf-8")
    assert "data-restore-project" in admin and "NM.server.projects.unarchive(" in admin
    restore = admin[admin.index('t.closest("[data-restore-project]")') :]
    restore = restore[: restore.index("return;\n    }")]
    assert "NM.toast(" in restore and 'action: "archive"' in restore
    assert "fail(err)" in restore
    assert "data-archive-ask" in admin  # archiving still asks first
