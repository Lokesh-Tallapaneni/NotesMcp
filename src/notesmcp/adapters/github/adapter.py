"""GitHubAdapter: StorageAdapter backed by GitHub Issues + a local SQLite cache."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from notesmcp.adapters._http_errors import translate_http_error
from notesmcp.adapters.github._constants import CloseReason, IssueState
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
    item_to_cache_params,
    project_to_cache_params,
    row_to_item,
    row_to_project,
    row_to_tag,
    tag_to_cache_params,
)
from notesmcp.adapters.github.cache import _Cache
from notesmcp.adapters.github.client import _GitHubClient
from notesmcp.adapters.row_utils import parse_tag_csv as _parse_tag_csv
from notesmcp.core.errors import (
    AdapterError,
    ConflictError,
    CycleError,
    NotFoundError,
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
        await self._cache.set_sync_state("last_sync_at", datetime.now(UTC).isoformat())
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
            existing_id = await self._cache.get_project_id_by_external_id(row["gh_milestone_id"])
            if existing_id is not None:
                row["id"] = existing_id
                # Preserve local-only parent_id during re-sync
                existing = await self._cache.get_project_row(existing_id)
                if existing is not None:
                    row["parent_id"] = existing.get("parent_id")
            await self._cache.upsert_project(row)

    async def _sync_issues(self) -> None:
        params: dict[str, Any] = {"state": "all", "per_page": 100}
        last = await self._cache.get_sync_state("last_sync_at")
        if last is not None:
            params["since"] = last
        issues = await self._client.get_paginated(
            f"/repos/{self._owner}/{self._repo}/issues",
            params=params,
        )
        # Prefetch label name -> tag id once; labels were synced just above.
        tag_map = {r["name"]: r["id"] for r in await self._cache.list_tag_rows()}
        for issue in issues:
            # Skip pull requests (the issues endpoint includes them).
            if "pull_request" in issue:
                continue
            row = issue_to_cache_row(issue)
            existing_id = await self._cache.get_item_id_by_external_id(str(row["gh_number"]))
            if existing_id is not None:
                row["id"] = existing_id
            # Resolve milestone link to an existing project row; if the milestone
            # was not synced (race), null project_id rather than emit an orphan FK.
            if row["project_id"] is not None and issue.get("milestone"):
                ms_id = await self._cache.get_project_id_by_external_id(
                    str(issue["milestone"]["number"])
                )
                row["project_id"] = ms_id
            await self._cache.upsert_item_preserving_local(row)
            # Replace label set in cache using the prefetched name -> id map.
            label_tag_ids: set[str] = set()
            for label_name in issue_label_names(issue):
                tid = tag_map.get(label_name)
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
        label_names = await self._cache.resolve_tag_names(item.tag_ids)
        body = item_to_issue_create_body(
            item, label_names=label_names, milestone_gh_id=milestone_gh_id
        )
        resp = await self._client.post(f"/repos/{self._owner}/{self._repo}/issues", json=body)
        if resp.status_code != 201:
            raise translate_http_error(resp, backend=_BACKEND, what="create issue")
        issue = resp.json()
        gh_number = int(issue["number"])
        state = IssueState(issue["state"])
        closed_at_iso: str | None = issue.get("closed_at")
        api_updated_at: str = issue["updated_at"]
        api_created_at: str = issue["created_at"]
        etag: str | None = resp.headers.get("ETag")
        close_error: Exception | None = None
        if item.done and state != IssueState.CLOSED:
            try:
                patch_resp = await self._client.patch(
                    f"/repos/{self._owner}/{self._repo}/issues/{gh_number}",
                    json={
                        "state": IssueState.CLOSED.value,
                        "state_reason": CloseReason.COMPLETED.value,
                    },
                )
            except AdapterError as exc:
                close_error = exc
                patch_resp = None
            if patch_resp is not None and patch_resp.status_code != 200:
                close_error = translate_http_error(
                    patch_resp, backend=_BACKEND, what="close-after-create"
                )
            elif patch_resp is not None:
                patch_json = patch_resp.json()
                state = IssueState.CLOSED
                closed_at_iso = patch_json.get("closed_at")
                api_updated_at = patch_json.get("updated_at", api_updated_at)
                etag = patch_resp.headers.get("ETag")
        # The remote issue exists now: cache it before surfacing a failed close, so a retry
        # finds the row (ConflictError) instead of creating a duplicate issue.
        row = item_to_cache_params(
            item,
            gh_number=gh_number,
            state=state,
            closed_at=closed_at_iso,
            etag=etag,
            created_at=api_created_at,
            updated_at=api_updated_at,
        )
        await self._cache.upsert_item(row)
        await self._cache.set_item_tag_ids(item.id, {str(t) for t in item.tag_ids})
        if close_error is not None:
            raise close_error

    async def update_item(self, item: Item) -> None:
        current = await self._cache.get_item_row(item.id)
        if current is None:
            raise NotFoundError(f"item {item.id} not found")
        gh_number = current["gh_number"]
        new_milestone_gh_id = await self._resolve_milestone(item.project_id)
        label_names = await self._cache.resolve_tag_names(item.tag_ids)
        # Decide state field
        currently_closed = current["state"] == IssueState.CLOSED.value
        state_field: str | None = None
        if item.done and not currently_closed:
            state_field = IssueState.CLOSED.value
        elif not item.done and currently_closed:
            state_field = IssueState.OPEN.value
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
        if state_field == IssueState.CLOSED.value:
            body["state_reason"] = CloseReason.COMPLETED.value
        resp = await self._client.patch(
            f"/repos/{self._owner}/{self._repo}/issues/{gh_number}", json=body
        )
        if resp.status_code == 404:
            raise NotFoundError(f"item {item.id} not found on GitHub")
        if resp.status_code != 200:
            raise translate_http_error(resp, backend=_BACKEND, what="update")
        issue = resp.json()
        api_state = IssueState(issue["state"])
        row = item_to_cache_params(
            item,
            gh_number=gh_number,
            state=api_state,
            closed_at=issue.get("closed_at"),
            etag=resp.headers.get("ETag"),
            created_at=issue["created_at"],
            updated_at=issue["updated_at"],
        )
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
        row = await self._cache.get_project_row(str(project_id))
        if row is None:
            raise NotFoundError(f"project {project_id} not found")
        return row_to_project(row)

    async def create_project(self, project: Project) -> None:
        if await self._cache.get_project_row(str(project.id)) is not None:
            raise ConflictError(f"project {project.id} already exists")
        # parent_id is cache-only; verify parent exists locally if set
        if (
            project.parent_id is not None
            and await self._cache.get_project_row(str(project.parent_id)) is None
        ):
            raise NotFoundError(f"parent project {project.parent_id} not found")
        body = {
            "title": project.name,
            "state": IssueState.CLOSED.value if project.archived else IssueState.OPEN.value,
        }
        resp = await self._client.post(f"/repos/{self._owner}/{self._repo}/milestones", json=body)
        if resp.status_code != 201:
            raise translate_http_error(resp, backend=_BACKEND, what="create milestone")
        milestone = resp.json()
        row = project_to_cache_params(
            project,
            gh_milestone_id=int(milestone["number"]),
            created_at=milestone["created_at"],
            updated_at=milestone["updated_at"],
        )
        await self._cache.upsert_project(row)

    async def update_project(self, project: Project) -> None:
        if project.parent_id is not None and await self._cache.has_project_ancestor_cycle(
            str(project.id), str(project.parent_id)
        ):
            raise CycleError(f"project {project.id} parent would create cycle")
        gh_number = await self._cache.get_project_gh_id(project.id)
        if gh_number is None:
            raise NotFoundError(f"project {project.id} not found")
        body = {
            "title": project.name,
            "state": IssueState.CLOSED.value if project.archived else IssueState.OPEN.value,
        }
        resp = await self._client.patch(
            f"/repos/{self._owner}/{self._repo}/milestones/{gh_number}",
            json=body,
        )
        if resp.status_code == 404:
            raise NotFoundError(f"project {project.id} not found on GitHub")
        if resp.status_code != 200:
            raise translate_http_error(resp, backend=_BACKEND, what="update milestone")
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
            json={"state": IssueState.CLOSED.value},
        )
        if resp.status_code == 404:
            raise NotFoundError(f"project {project_id} not found on GitHub")
        if resp.status_code != 200:
            raise translate_http_error(resp, backend=_BACKEND, what="archive milestone")
        await self._cache.set_project_archived(str(project_id), True)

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
            raise translate_http_error(resp, backend=_BACKEND, what="create label")
        else:
            label = resp.json()
        gh_label_id = int(label["id"])
        tag = Tag(id=TagId(f"gh-label-{gh_label_id}"), name=label["name"])
        await self._cache.upsert_tag(tag_to_cache_params(tag, gh_label_id=gh_label_id))
        return tag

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
        base = await self._cache.base_sync_status(
            projects_key="milestones_cached", tags_key="labels_cached"
        )
        return {
            "backend": _BACKEND,
            "owner": self._owner,
            "repo": self._repo,
            **base,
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

    # _resolve_label_names hoisted to PerBackendSqliteCache.resolve_tag_names (F19)


__all__ = ["GitHubAdapter"]
