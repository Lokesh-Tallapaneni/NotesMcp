"""API payload ↔ domain mapping for the GitHub adapter.

These helpers translate between the GitHub REST API JSON shape and the
parameter dicts our local cache expects. They are pure functions: no I/O,
no cache or client coupling.

ID conventions:
- Issue cache id:      f"gh-issue-{issue.number}"
- Milestone cache id:  f"gh-milestone-{milestone.number}"  (per-repo number)
- Label cache id:      f"gh-label-{label.id}"
"""

from __future__ import annotations

from typing import Any, Final

from notesmcp.adapters.github._constants import IssueState
from notesmcp.core.models import Item

# Cache id helpers ----------------------------------------------------------


def issue_cache_id(gh_number: int) -> str:
    return f"gh-issue-{gh_number}"


def milestone_cache_id(gh_milestone_id: int) -> str:
    return f"gh-milestone-{gh_milestone_id}"


def label_cache_id(gh_label_id: int) -> str:
    return f"gh-label-{gh_label_id}"


# Issue --------------------------------------------------------------------


def issue_to_cache_row(
    issue: dict[str, Any],
    *,
    etag: str | None = None,
) -> dict[str, Any]:
    """Convert a GitHub Issue JSON payload into a cache row dict.

    Local-only fields (due_at, snoozed_until, archived) default to None/0.
    Callers re-syncing existing items should merge with current cache state.

    `project_id` is synthesized from the milestone number and may not exist
    in the cache yet (milestone sync races). Callers MUST resolve it against
    `gh_projects` and null it when no matching row exists to avoid orphan FK
    inserts.
    """
    number = int(issue["number"])
    milestone = issue.get("milestone")
    project_id = milestone_cache_id(int(milestone["number"])) if milestone else None
    return {
        "id": issue_cache_id(number),
        "gh_number": number,
        "title": issue["title"],
        "body": issue.get("body") or "",
        "state": issue["state"],
        "closed_at": issue.get("closed_at"),
        "due_at": None,
        "snoozed_until": None,
        "project_id": project_id,
        "created_at": issue["created_at"],
        "updated_at": issue["updated_at"],
        "archived": 0,
        "etag": etag,
    }


def issue_label_ids(issue: dict[str, Any]) -> list[str]:
    """Return the cache tag IDs for every label on this issue."""
    return [label_cache_id(int(lbl["id"])) for lbl in issue.get("labels", [])]


def issue_label_names(issue: dict[str, Any]) -> list[str]:
    """Return the label names on this issue (used when posting new issues)."""
    return [lbl["name"] for lbl in issue.get("labels", [])]


def item_to_issue_create_body(
    item: Item, *, label_names: list[str], milestone_gh_id: int | None
) -> dict[str, Any]:
    """Build a POST /issues body from a domain Item.

    Local-only fields (due_at, snoozed_until, archived, dependencies) are
    intentionally excluded — they live only in the cache.
    """
    body: dict[str, Any] = {
        "title": item.title,
        "body": item.body,
    }
    if label_names:
        body["labels"] = label_names
    if milestone_gh_id is not None:
        body["milestone"] = milestone_gh_id
    return body


# Sentinel for omit-vs-clear semantics in update payloads.
UNSET: Final[object] = object()


def item_to_issue_update_body(
    item: Item,
    *,
    label_names: list[str] | None,
    milestone_gh_id: int | None | object,
    state: str | None,
) -> dict[str, Any]:
    """Build a PATCH /issues/{n} body.

    Pass label_names=None to omit labels (no change).
    Pass milestone_gh_id=UNSET to omit milestone; pass None to clear it.
    """
    body: dict[str, Any] = {
        "title": item.title,
        "body": item.body,
    }
    if label_names is not None:
        body["labels"] = label_names
    if milestone_gh_id is not UNSET:
        body["milestone"] = milestone_gh_id
    if state is not None:
        body["state"] = state
    return body


# Milestone ----------------------------------------------------------------


def milestone_to_cache_row(milestone: dict[str, Any]) -> dict[str, Any]:
    """Convert a GitHub Milestone JSON payload into a cache row dict.

    The cache stores `gh_milestone_id` as the *per-repo number* — the same
    value the API uses to address milestones in PATCH/DELETE URLs.
    """
    number = int(milestone["number"])
    return {
        "id": milestone_cache_id(number),
        "gh_milestone_id": number,
        "name": milestone["title"],
        "parent_id": None,
        "archived": 1 if milestone.get("state") == IssueState.CLOSED.value else 0,
        "created_at": milestone["created_at"],
        "updated_at": milestone["updated_at"],
    }


# Label --------------------------------------------------------------------


def label_to_cache_row(label: dict[str, Any]) -> dict[str, Any]:
    gh_id = int(label["id"])
    return {
        "id": label_cache_id(gh_id),
        "gh_label_id": gh_id,
        "name": label["name"],
    }
