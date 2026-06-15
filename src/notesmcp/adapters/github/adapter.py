"""GitHubAdapter: StorageAdapter backed by GitHub Issues + a local SQLite cache."""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from notesmcp.adapters.github._mapping import (
    UNSET,
    issue_label_names,
    issue_to_cache_row,
    item_to_issue_create_body,
    item_to_issue_update_body,
    label_to_cache_row,
    milestone_to_cache_row,
)
from notesmcp.adapters.github._row import (
    row_to_item,
    row_to_project,
    row_to_tag,
)
from notesmcp.adapters.github.cache import _Cache
from notesmcp.adapters.github.client import _GitHubClient
from notesmcp.core.errors import (
    AdapterError,
    ConflictError,
    CycleError,
    NotFoundError,
    ValidationError,
)
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, ItemQuery, Project, Tag
from notesmcp.core.ports import BackendInfo

logger = logging.getLogger(__name__)

_BACKEND = "github"


class GitHubAdapter:
    """Storage adapter writing through to GitHub Issues with a local cache."""

    def __init__(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        cache_path: Path,
        request_timeout: float = 30.0,
    ) -> None:
        self._client = _GitHubClient(
            token=token, owner=owner, repo=repo, request_timeout=request_timeout
        )
        self._cache = _Cache(path=cache_path)
        self._owner = owner
        self._repo = repo

    @property
    def owner(self) -> str:
        return self._owner

    @property
    def repo(self) -> str:
        return self._repo

    async def open(self) -> None:
        await self._cache.open()
        await self._cache.migrate()
        await self._client.open()
        logger.info(
            "github adapter opened",
            extra={"owner": self._owner, "repo": self._repo},
        )

    async def close(self) -> None:
        await self._client.close()
        await self._cache.close()

    async def migrate(self) -> None:
        await self._cache.migrate()

    async def schema_versions(self) -> list[int]:
        return await self._cache.schema_versions()

    async def backend_info(self) -> BackendInfo:
        return {
            "backend": _BACKEND,
            "identity": {"repo": f"{self._owner}/{self._repo}"},
            "is_remote": True,
        }

    async def sync(self) -> None:
        await self._sync_labels()
        await self._sync_milestones()
        await self._sync_issues()
        await self._cache.set_last_sync_at(datetime.now(UTC).isoformat())
        logger.info(
            "github sync completed",
            extra={
                "owner": self._owner,
                "repo": self._repo,
                "ratelimit_remaining": self._client.ratelimit_remaining,
            },
        )

    async def _sync_labels(self) -> None:
        labels = await self._client.get_paginated(
            f"/repos/{self._owner}/{self._repo}/labels",
            params={"per_page": 100},
        )
        for label in labels:
            row = label_to_cache_row(label)
            existing_id = await self._cache.get_tag_id_by_name(label["name"])
            if existing_id is not None:
                row["id"] = existing_id
            await self._cache.upsert_tag(row)

    async def _sync_milestones(self) -> None:
        milestones = await self._client.get_paginated(
            f"/repos/{self._owner}/{self._repo}/milestones",
            params={"state": "all", "per_page": 100},
        )
        for milestone in milestones:
            row = milestone_to_cache_row(milestone)
            existing_id = await self._cache.get_project_id_by_gh_milestone_id(
                row["gh_milestone_id"]
            )
            if existing_id is not None:
                row["id"] = existing_id
                # Preserve local-only parent_id during re-sync
                existing_rows = await self._cache.list_project_rows(include_archived=True)
                existing = next((r for r in existing_rows if r["id"] == existing_id), None)
                if existing is not None:
                    row["parent_id"] = existing.get("parent_id")
            await self._cache.upsert_project(row)

    async def _sync_issues(self) -> None:
        params: dict[str, Any] = {"state": "all", "per_page": 100}
        last = await self._cache.get_last_sync_at()
        if last is not None:
            params["since"] = last
        issues = await self._client.get_paginated(
            f"/repos/{self._owner}/{self._repo}/issues",
            params=params,
        )
        for issue in issues:
            # Skip pull requests (the issues endpoint includes them).
            if "pull_request" in issue:
                continue
            row = issue_to_cache_row(issue)
            existing_id = await self._cache.get_item_id_by_gh_number(row["gh_number"])
            if existing_id is not None:
                row["id"] = existing_id
                existing_row = await self._cache.get_item_row(existing_id)
                if existing_row is not None:
                    # Preserve local-only fields the API does not know about.
                    row["due_at"] = existing_row["due_at"]
                    row["snoozed_until"] = existing_row["snoozed_until"]
                    row["archived"] = existing_row["archived"]
            # Resolve milestone link via existing project id if the cache uses
            # a different (service-provided) id for this milestone.
            if row["project_id"] is not None and issue.get("milestone"):
                ms_id = await self._cache.get_project_id_by_gh_milestone_id(
                    int(issue["milestone"]["number"])
                )
                if ms_id is not None:
                    row["project_id"] = ms_id
            await self._cache.upsert_item(row)
            # Replace label set in cache.
            label_tag_ids: set[str] = set()
            for label_name in issue_label_names(issue):
                tid = await self._cache.get_tag_id_by_name(label_name)
                if tid:
                    label_tag_ids.add(tid)
            await self._cache.set_item_tag_ids(row["id"], label_tag_ids)

    # Items --------------------------------------------------------------
    async def get_item(self, item_id: ItemId) -> Item:
        row = await self._cache.get_item_row(item_id)
        if row is None:
            raise NotFoundError(f"item {item_id} not found")
        tag_ids = await self._cache.get_item_tag_ids(item_id)
        return row_to_item(row, frozenset(TagId(t) for t in tag_ids))

    async def create_item(self, item: Item) -> None:
        if await self._cache.get_item_row(item.id) is not None:
            raise ConflictError(f"item {item.id} already exists")
        milestone_gh_id = await self._resolve_milestone(item.project_id)
        label_names = await self._resolve_label_names(item.tag_ids)
        body = item_to_issue_create_body(
            item, label_names=label_names, milestone_gh_id=milestone_gh_id
        )
        resp = await self._client.post(f"/repos/{self._owner}/{self._repo}/issues", json=body)
        if resp.status_code == 422:
            raise ValidationError(field="payload", reason=self._error_msg(resp))
        if resp.status_code != 201:
            raise AdapterError(
                backend=_BACKEND,
                message=f"create issue failed: {resp.status_code} {self._error_msg(resp)}",
            )
        issue = resp.json()
        row = issue_to_cache_row(issue, etag=resp.headers.get("ETag"))
        # Override deterministic id with the service-provided id
        row["id"] = item.id
        # Override deterministic project_id with the service-provided one — the
        # FK in gh_items.project_id references gh_projects.id, which uses the
        # service id (not the gh-milestone-{number} key).
        row["project_id"] = item.project_id
        # Re-overlay local-only fields from the inbound Item
        row["due_at"] = item.due_at.isoformat() if item.due_at else None
        row["snoozed_until"] = item.snoozed_until.isoformat() if item.snoozed_until else None
        row["archived"] = 1 if item.archived else 0
        # Close after creation if the item was already marked done
        if item.done and issue["state"] != "closed":
            patch_resp = await self._client.patch(
                f"/repos/{self._owner}/{self._repo}/issues/{issue['number']}",
                json={"state": "closed", "state_reason": "completed"},
            )
            if patch_resp.status_code != 200:
                raise AdapterError(
                    backend=_BACKEND,
                    message=(
                        f"close-after-create failed: {patch_resp.status_code} "
                        f"{self._error_msg(patch_resp)}"
                    ),
                )
            row.update(
                state="closed",
                closed_at=patch_resp.json().get("closed_at"),
                updated_at=patch_resp.json().get("updated_at", row["updated_at"]),
                etag=patch_resp.headers.get("ETag"),
            )
        try:
            await self._cache.upsert_item(row)
        except sqlite3.IntegrityError as e:
            raise ConflictError(f"item {item.id} cache write failed: {e}") from e
        await self._cache.set_item_tag_ids(item.id, {str(t) for t in item.tag_ids})

    async def update_item(self, item: Item) -> None:
        current = await self._cache.get_item_row(item.id)
        if current is None:
            raise NotFoundError(f"item {item.id} not found")
        gh_number = current["gh_number"]
        new_milestone_gh_id = await self._resolve_milestone(item.project_id)
        label_names = await self._resolve_label_names(item.tag_ids)
        # Decide state field
        currently_closed = current["state"] == "closed"
        state_field: str | None = None
        if item.done and not currently_closed:
            state_field = "closed"
        elif not item.done and currently_closed:
            state_field = "open"
        # Only send milestone if it changed
        milestone_field: Any = (
            new_milestone_gh_id if current["project_id"] != item.project_id else UNSET
        )
        body = item_to_issue_update_body(
            item,
            label_names=label_names,
            milestone_gh_id=milestone_field,
            state=state_field,
        )
        # state_reason rider when closing
        if state_field == "closed":
            body["state_reason"] = "completed"
        resp = await self._client.patch(
            f"/repos/{self._owner}/{self._repo}/issues/{gh_number}", json=body
        )
        if resp.status_code == 404:
            raise NotFoundError(f"item {item.id} not found on GitHub")
        if resp.status_code == 422:
            raise ValidationError(field="payload", reason=self._error_msg(resp))
        if resp.status_code != 200:
            raise AdapterError(
                backend=_BACKEND,
                message=f"update failed: {resp.status_code} {self._error_msg(resp)}",
            )
        issue = resp.json()
        row = issue_to_cache_row(issue, etag=resp.headers.get("ETag"))
        row["id"] = item.id
        row["project_id"] = item.project_id
        row["due_at"] = item.due_at.isoformat() if item.due_at else None
        row["snoozed_until"] = item.snoozed_until.isoformat() if item.snoozed_until else None
        row["archived"] = 1 if item.archived else 0
        await self._cache.upsert_item(row)
        await self._cache.set_item_tag_ids(item.id, {str(t) for t in item.tag_ids})

    async def archive_item(self, item_id: ItemId) -> None:
        current = await self._cache.get_item_row(item_id)
        if current is None:
            raise NotFoundError(f"item {item_id} not found")
        await self._cache.set_item_archived(item_id, True)

    async def find_items(self, query: ItemQuery) -> list[Item]:
        # GitHub items are always tasks — short-circuit if filter excludes them.
        if query.is_task is False:
            return []
        rows = await self._cache.find_item_rows(
            project_id=str(query.project_id) if query.project_id else None,
            tag_ids=frozenset(str(t) for t in query.tag_ids),
            is_task=query.is_task,
            done=query.done,
            due_before=query.due_before.isoformat() if query.due_before else None,
            due_after=query.due_after.isoformat() if query.due_after else None,
            include_snoozed=query.include_snoozed,
            include_archived=query.include_archived,
            ready_only=query.ready_only,
            limit=query.limit,
            offset=query.offset,
            order_by=query.order_by,
            order=query.order,
        )
        return [row_to_item(r, _parse_tag_csv(r["tag_ids_csv"])) for r in rows]

    # Projects -----------------------------------------------------------
    async def get_project(self, project_id: ProjectId) -> Project:
        rows = await self._cache.list_project_rows(include_archived=True)
        for r in rows:
            if r["id"] == project_id:
                return row_to_project(r)
        raise NotFoundError(f"project {project_id} not found")

    async def create_project(self, project: Project) -> None:
        existing = await self._cache.list_project_rows(include_archived=True)
        if any(r["id"] == str(project.id) for r in existing):
            raise ConflictError(f"project {project.id} already exists")
        # parent_id is cache-only; verify parent exists locally if set
        if project.parent_id is not None and not any(
            r["id"] == str(project.parent_id) for r in existing
        ):
            raise NotFoundError(f"parent project {project.parent_id} not found")
        body = {
            "title": project.name,
            "state": "closed" if project.archived else "open",
        }
        resp = await self._client.post(f"/repos/{self._owner}/{self._repo}/milestones", json=body)
        if resp.status_code == 422:
            raise ValidationError(field="payload", reason=self._error_msg(resp))
        if resp.status_code != 201:
            raise AdapterError(
                backend=_BACKEND,
                message=f"create milestone failed: {resp.status_code} {self._error_msg(resp)}",
            )
        milestone = resp.json()
        row = milestone_to_cache_row(milestone)
        row["id"] = project.id  # preserve service-provided id
        row["parent_id"] = str(project.parent_id) if project.parent_id else None
        try:
            await self._cache.upsert_project(row)
        except sqlite3.IntegrityError as e:
            raise ConflictError(f"project {project.id} cache write failed: {e}") from e

    async def update_project(self, project: Project) -> None:
        # Cycle detection: walk parent_id ancestry in the cache
        if project.parent_id is not None:
            cursor: str | None = str(project.parent_id)
            seen: set[str] = set()
            while cursor is not None:
                if cursor == str(project.id):
                    raise CycleError(f"project {project.id} parent would create cycle")
                if cursor in seen:
                    break
                seen.add(cursor)
                rows = await self._cache.list_project_rows(include_archived=True)
                next_cursor: str | None = None
                for r in rows:
                    if r["id"] == cursor:
                        next_cursor = r.get("parent_id")
                        break
                cursor = next_cursor
        gh_number = await self._cache.get_project_gh_id(project.id)
        if gh_number is None:
            raise NotFoundError(f"project {project.id} not found")
        body = {
            "title": project.name,
            "state": "closed" if project.archived else "open",
        }
        resp = await self._client.patch(
            f"/repos/{self._owner}/{self._repo}/milestones/{gh_number}",
            json=body,
        )
        if resp.status_code == 404:
            raise NotFoundError(f"project {project.id} not found on GitHub")
        if resp.status_code == 422:
            raise ValidationError(field="payload", reason=self._error_msg(resp))
        if resp.status_code != 200:
            raise AdapterError(
                backend=_BACKEND,
                message=f"update milestone failed: {resp.status_code} {self._error_msg(resp)}",
            )
        milestone = resp.json()
        row = milestone_to_cache_row(milestone)
        row["id"] = project.id
        row["parent_id"] = str(project.parent_id) if project.parent_id else None
        await self._cache.upsert_project(row)

    async def archive_project(self, project_id: ProjectId) -> None:
        gh_number = await self._cache.get_project_gh_id(project_id)
        if gh_number is None:
            raise NotFoundError(f"project {project_id} not found")
        resp = await self._client.patch(
            f"/repos/{self._owner}/{self._repo}/milestones/{gh_number}",
            json={"state": "closed"},
        )
        if resp.status_code == 404:
            raise NotFoundError(f"project {project_id} not found on GitHub")
        if resp.status_code != 200:
            raise AdapterError(
                backend=_BACKEND,
                message=f"archive milestone failed: {resp.status_code} {self._error_msg(resp)}",
            )
        milestone = resp.json()
        row = milestone_to_cache_row(milestone)
        row["id"] = project_id
        # Preserve existing parent_id (archive doesn't change hierarchy)
        existing_rows = await self._cache.list_project_rows(include_archived=True)
        existing = next((r for r in existing_rows if r["id"] == str(project_id)), None)
        row["parent_id"] = existing.get("parent_id") if existing else None
        await self._cache.upsert_project(row)

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        rows = await self._cache.list_project_rows(include_archived=include_archived)
        return [row_to_project(r) for r in rows]

    # Tags ---------------------------------------------------------------
    async def get_or_create_tag(self, name: str) -> Tag:
        existing_id = await self._cache.get_tag_id_by_name(name)
        if existing_id is not None:
            return Tag(id=TagId(existing_id), name=name)
        resp = await self._client.post(
            f"/repos/{self._owner}/{self._repo}/labels",
            json={"name": name},
        )
        if resp.status_code == 422:
            # Race: label name already exists — recover via GET /labels/{name}.
            get_resp = await self._client.get(f"/repos/{self._owner}/{self._repo}/labels/{name}")
            if get_resp.status_code != 200:
                raise AdapterError(
                    backend=_BACKEND,
                    message=f"label race recovery failed: {get_resp.status_code}",
                )
            label = get_resp.json()
        elif resp.status_code != 201:
            raise AdapterError(
                backend=_BACKEND,
                message=f"create label failed: {resp.status_code} {self._error_msg(resp)}",
            )
        else:
            label = resp.json()
        row = label_to_cache_row(label)
        await self._cache.upsert_tag(row)
        return Tag(id=TagId(row["id"]), name=label["name"])

    async def list_tags(self) -> list[Tag]:
        rows = await self._cache.list_tag_rows()
        return [row_to_tag(r) for r in rows]

    # Dependencies -------------------------------------------------------
    async def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        if blocker == blocked:
            raise CycleError("item cannot block itself")
        if await self._cache.get_item_row(blocker) is None:
            raise NotFoundError(f"item {blocker} not found")
        if await self._cache.get_item_row(blocked) is None:
            raise NotFoundError(f"item {blocked} not found")
        if await self._cache.has_dep_cycle(str(blocker), str(blocked)):
            raise CycleError(f"dependency {blocker} -> {blocked} would create a cycle")
        await self._cache.add_dependency(str(blocker), str(blocked))

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        await self._cache.remove_dependency(str(blocker), str(blocked))

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        ids = await self._cache.list_blockers(str(item_id))
        return [ItemId(i) for i in ids]

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        ids = await self._cache.list_blocked_by(str(item_id))
        return [ItemId(i) for i in ids]

    async def search(self, text: str, limit: int = 50) -> list[Item]:
        rows = await self._cache.search_item_rows(text, limit)
        return [row_to_item(r, _parse_tag_csv(r["tag_ids_csv"])) for r in rows]

    async def sync_status(self) -> dict[str, Any]:
        """Diagnostic snapshot of cache state and rate-limit. No API call."""
        last_sync = await self._cache.get_last_sync_at()
        item_rows = await self._cache.find_item_rows(
            include_archived=True, include_snoozed=True, limit=10_000
        )
        project_rows = await self._cache.list_project_rows(include_archived=True)
        tag_rows = await self._cache.list_tag_rows()
        return {
            "backend": _BACKEND,
            "owner": self._owner,
            "repo": self._repo,
            "last_sync_at": last_sync,
            "items_cached": len(item_rows),
            "milestones_cached": len(project_rows),
            "labels_cached": len(tag_rows),
            "ratelimit_remaining": self._client.ratelimit_remaining,
            "ratelimit_resets_at": self._client.ratelimit_resets_at,
        }

    # Private helpers --------------------------------------------------------

    async def _resolve_milestone(self, project_id: ProjectId | None) -> int | None:
        if project_id is None:
            return None
        gh_id = await self._cache.get_project_gh_id(project_id)
        if gh_id is None:
            raise NotFoundError(f"project {project_id} not found")
        return gh_id

    async def _resolve_label_names(self, tag_ids: frozenset[TagId]) -> list[str]:
        names: list[str] = []
        for tid in tag_ids:
            name = await self._cache.get_tag_name(tid)
            if name is None:
                raise NotFoundError(f"tag {tid} not found")
            names.append(name)
        return names

    @staticmethod
    def _error_msg(resp: httpx.Response) -> str:
        try:
            data = resp.json()
            if isinstance(data, dict):
                return str(data.get("message", resp.text[:200]))
        except ValueError:
            pass
        return resp.text[:200]


def _parse_tag_csv(value: str) -> frozenset[TagId]:
    if not value:
        return frozenset()
    return frozenset(TagId(t) for t in value.split(","))


__all__ = ["GitHubAdapter"]
