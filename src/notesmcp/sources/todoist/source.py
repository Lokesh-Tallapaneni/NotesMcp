"""TodoistSource — SourceProvider wrapping the Sync API v1 client.

Reuses the legacy `TodoistClient` for auth, rate-limit accounting, and the
POST `/api/v1/sync` endpoint, then maps each item → `UnifiedCache.upsert_item`.
Bypasses the legacy `_Cache` (which targets the now-deprecated `td_items`
schema) and writes straight to the unified `items` table.

Identity matching uses the Todoist `responsible_uid` against
the ``user_id`` credential. On personal / non-shared projects Todoist returns
`responsible_uid: null`, which is treated as "not assigned" rather than an
error. Each run lists active tasks with a full sync (`sync_token="*"`); deletions
and completions come from an incremental sync from the token stored per source.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any, ClassVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from notesmcp.adapters.http_base import RateLimitedError
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.core.errors import AdapterError, ConfigError, NotFoundError, ValidationError
from notesmcp.core.ids import new_project_id
from notesmcp.core.mentions import find_mentions, replace_mentions
from notesmcp.core.recurrence import Rule
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.providers.base import BaseSource, RateLimitedClient
from notesmcp.providers.context import ProviderContext
from notesmcp.providers.contract import (
    Comment,
    HealthCheck,
    ProjectPerson,
    RemoteHit,
    SyncResult,
)
from notesmcp.providers.item_meta import ItemMeta, Person
from notesmcp.providers.kit import (
    RemoteLabelEditor,
    follow_cursor,
    is_assigned_to_me,
    resolve_or_mint,
    sync_tags,
)
from notesmcp.providers.sync import in_pages, track_sync
from notesmcp.providers.timestamps import ms_since, parse_iso
from notesmcp.sources._budget import Periodic, SyncBudget
from notesmcp.sources._relations import ItemRef, RelationRefs, apply_relations
from notesmcp.sources.todoist.client import SyncTokenRejected, TodoistClient
from notesmcp.sources.todoist.spec import TODOIST_SPEC

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

_BACKEND = TODOIST_SPEC.name
# Pull projects alongside items so the dashboard's projects panel populates and
# each task gets a project_id matching its Todoist project.
# The full sync also reads the account and its collaborators: the names assignees are shown by.
_RESOURCE_TYPES = ["items", "projects", "user", "collaborators"]
# Sync API command error codes: the object does not exist, or an argument was rejected.
_NOT_FOUND_CODES = frozenset({22, 25})
_INVALID_ARGUMENT_CODES = frozenset({8, 15, 28})


@dataclass(slots=True)
class _Delta:
    """What an incremental sync from the stored token reported."""

    deleted: int = 0
    completed: list[dict[str, Any]] = field(default_factory=list)
    # Open tasks added or edited since the token.
    changed: list[dict[str, Any]] = field(default_factory=list)
    # True when there was no usable token: completions since the last run are unknown.
    from_scratch: bool = False
    # Stored only after the run that applies this delta has finished.
    next_token: str | None = None


# Stored as "todoist:sync_token"; the store adds the source name.
_SYNC_TOKEN = "sync_token"
# When the whole active task list was last read; deltas carry the changes in between, and the
# full listing every few hours catches anything a delta missed.
_FULL_LISTED_AT = "full_listed_at"
_FULL_LISTING_EVERY = timedelta(hours=6)


# A Todoist task id: letters and digits (v1), digits (older ids). Hyphens and underscores are
# allowed too; none of these can step out of the /tasks/{id} path, as ".", "/" or "?" could.
_TASK_ID = re.compile(r"[A-Za-z0-9_-]+")


class TodoistSource(BaseSource):
    name = TODOIST_SPEC.name
    is_remote = True
    people_unavailable_note = "Only shared Todoist projects can assign."

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = TODOIST_SPEC.credentials

    def __init__(self, ctx: ProviderContext) -> None:
        self._store = ctx.store
        self._settings = ctx.settings
        self._user_id = ctx.cred("user_id")
        self._zone = ctx.zone
        self._clock = ctx.clock
        self._full_listing = Periodic(ctx.store, _FULL_LISTED_AT, _FULL_LISTING_EVERY, ctx.clock)
        self._client = TodoistClient(
            token=ctx.cred("token"), request_timeout=ctx.settings.request_timeout, clock=ctx.clock
        )
        self._people: dict[str, str] | None = None
        self._last_sync_at: datetime | None = None
        self._last_error: str | None = None
        # Map Todoist project id → internal project id, refreshed every sync.
        self._project_id_map: dict[str, str] = {}
        # Defense-in-depth for read-modify-write label ops. The aggregator's
        # per-source lock covers calls via AggregatorService; this lock covers
        # any direct provider invocation (tests, webhook handlers, future
        # callers that bypass the aggregator).
        self._labels = RemoteLabelEditor(
            read=self._read_task_labels,
            write=self._write_task_labels,
            ensure_open=self._ensure_open,
        )

    @classmethod
    async def from_context(cls, ctx: ProviderContext) -> TodoistSource:
        cls.CREDENTIAL_SCHEMA.validate_required(ctx.creds)
        return cls(ctx)

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        budget = SyncBudget.from_settings(self._settings)
        async with track_sync(self.name, logger) as state:
            await self._ensure_open()
            delta = await self._read_delta()
            state.deleted += delta.deleted
            full_listing = delta.from_scratch or await self._full_listing.due()
            types = [t for t in _RESOURCE_TYPES if full_listing or t != "items"]
            resp = await self._client.sync(sync_token="*", resource_types=types)
            # Read again each run, so a new collaborator's name shows.
            self._people = _names_of(resp)
            # Projects first: tasks reference projects by id, so the mapping
            # has to exist before any _upsert_task runs.
            await self._sync_projects(resp.get("projects", []) or [])
            listed: set[str] = set()
            tasks: list[dict[str, Any]] = []
            # A full sync lists active tasks only; completions come from the delta.
            active = (resp.get("items", []) or []) if full_listing else delta.changed
            for task in [*active, *delta.completed]:
                if task.get("is_deleted") or str(task["id"]) in listed:
                    continue
                listed.add(str(task["id"]))
                tasks.append(task)
            for page in in_pages(tasks):
                async with self._store.transaction():
                    for task in page:
                        await self._store_task(task, identity)
                state.upserted += len(page)
            if delta.from_scratch:
                upserted, deleted, settled = await self._settle_unlisted(listed, identity, budget)
                state.upserted += upserted
                state.deleted += deleted
                # Unsettled tasks keep the token unsaved, so the next run starts from scratch.
                state.partial = not settled
            # Last, so a run that fails anywhere above (or here) re-reads the same delta.
            if delta.next_token and not state.partial:
                await self._store.set_checkpoint(_SYNC_TOKEN, delta.next_token)
                if full_listing:
                    await self._full_listing.ran()
        if state.synced_at is not None:
            self._last_sync_at = state.synced_at
        self._last_error = state.last_error
        return state.result

    async def _read_delta(self) -> _Delta:
        """Apply deletions Todoist reports since the last sync and return its completions.

        A full sync lists only active tasks, so deletions (``is_deleted``) and completions
        (``checked``) are only reported by a sync from the previous token. The token is kept
        per source, read before the full sync so a change in between is seen next time, and
        saved by ``sync`` only once the run has finished, so a failed run is replayed. A
        rejected token is dropped and the run starts from scratch, once.
        """
        token = await self._store.checkpoint(_SYNC_TOKEN)
        try:
            delta = await self._client.sync(sync_token=token or "*", resource_types=["items"])
        except SyncTokenRejected:
            logger.warning("todoist_sync_token_rejected", extra={"source": self.name})
            await self._store.clear_checkpoints()
            token = None
            delta = await self._client.sync(sync_token="*", resource_types=["items"])
        fresh = delta.get("sync_token")
        next_token = fresh if isinstance(fresh, str) and fresh else None
        if token is None:
            return _Delta(from_scratch=True, next_token=next_token)
        items = [t for t in delta.get("items", []) or [] if isinstance(t, dict)]
        removed = len(
            await self._store.remove_by_external_id(
                str(t["id"]) for t in items if t.get("is_deleted")
            )
        )
        kept = [t for t in items if not t.get("is_deleted")]
        return _Delta(
            deleted=removed,
            completed=[t for t in kept if _is_done(t)],
            changed=[t for t in kept if not _is_done(t)],
            next_token=next_token,
        )

    async def _settle_unlisted(
        self, listed: set[str], identity: str | None, budget: SyncBudget
    ) -> tuple[int, int, bool]:
        """Read each open cached task the full sync did not list: completed or deleted upstream.

        Only needed without a usable sync token, when no delta says which. One request per task,
        one at a time (each retried once after a 429); once the rate limit or the run's budget
        is spent it stops and keeps what it settled, and the next run reads only the tasks still
        open. Returns
        ``(upserted, deleted, every task settled)``.
        """
        rows = await self._store.find_items(
            done=False, include_archived=True, include_snoozed=True, limit=NO_LIMIT
        )
        unlisted = [str(r["external_id"]) for r in rows if str(r["external_id"]) not in listed]
        upserted = 0
        gone: list[str] = []
        settled = True
        for external_id in unlisted:
            if budget.exhausted:
                settled = False
                break
            budget.spend(1)
            try:
                resp = await self._client.request("GET", f"/api/v1/tasks/{external_id}")
            except RateLimitedError:
                logger.warning(
                    "todoist_settle_rate_limited",
                    extra={"source": self.name, "settled": upserted + len(gone)},
                )
                settled = False
                break
            if resp.status_code == 404:
                gone.append(external_id)
                continue
            task = self._client.parse_json(resp, what="task fetch")
            await self._upsert_task(task, identity)
            upserted += 1
        deleted = len(await self._store.remove_by_external_id(gone))
        return upserted, deleted, settled

    def rate_limited_client(self) -> RateLimitedClient:
        return self._client

    @property
    def identity(self) -> str:
        return self._user_id

    async def backend_info(self) -> dict[str, object]:
        return {
            "backend": self.name,
            "identity": {"user_id": self._user_id},
            "is_remote": True,
        }

    async def health_check(self) -> HealthCheck:
        t0 = datetime.now(UTC)
        try:
            await self._ensure_open()
        except (AdapterError, ConfigError, httpx.HTTPError) as e:
            return HealthCheck(
                healthy=False,
                latency_ms=ms_since(t0),
                exc_class=type(e).__name__,
            )
        return HealthCheck(healthy=True, latency_ms=ms_since(t0), exc_class=None)

    # Remote writes ------------------------------------------------------

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        """Close (complete) the Todoist task."""
        await self._ensure_open()
        resp = await self._client.request("POST", f"/api/v1/tasks/{external_id}/close")
        self._client.require_ok(resp, "todoist task close")

    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None:
        """Reopen the Todoist task."""
        await self._ensure_open()
        resp = await self._client.request("POST", f"/api/v1/tasks/{external_id}/reopen")
        self._client.require_ok(resp, "todoist task reopen")

    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None:
        """Update the Todoist task's due (None clears it); local midnight is sent as a day.

        A recurring task keeps its recurrence: the new date goes with the task's own
        recurrence string through the sync API's ``item_update``. Clearing uses the documented
        null-clear semantics rather than the natural-language `"no date"` parse.
        """
        await self._ensure_open()
        payload: dict[str, Any]
        if due_at is not None:
            due = (await self._fetch_task(external_id)).get("due")
            if isinstance(due, dict) and due.get("is_recurring") and due.get("string"):
                new_due: dict[str, Any] = {
                    "date": _recurring_due_date(
                        due_at, self._zone, floating=not due.get("timezone")
                    ),
                    "string": due["string"],
                }
                if due.get("lang"):
                    new_due["lang"] = due["lang"]
                await self._run_command("item_update", {"id": external_id, "due": new_due})
                return
            local = due_at.astimezone(self._zone)
            payload = (
                {"due_date": local.date().isoformat()}
                if local.time() == time()
                else {"due_datetime": due_at.isoformat()}
            )
        else:
            payload = {"due_date": None, "due_datetime": None, "due_string": None}
        resp = await self._client.request("POST", f"/api/v1/tasks/{external_id}", json=payload)
        self._client.require_ok(resp, "todoist task update")

    @staticmethod
    def format_repeat(rule: Rule) -> str:
        """The text Todoist reads as the same repeat ("every 2 weeks", "every weekday")."""
        if rule.unit == "weekdays":
            return "every weekday"
        singular = {"days": "day", "weeks": "week", "months": "month", "years": "year"}[rule.unit]
        return f"every {singular}" if rule.interval == 1 else f"every {rule.interval} {rule.unit}"

    @staticmethod
    def repeat_label(payload: Mapping[str, Any]) -> str | None:
        """What Todoist says the task repeats as, from its stored ``due``; None when it does not."""
        due = payload.get("due")
        if isinstance(due, Mapping) and due.get("is_recurring") and due.get("string"):
            return str(due["string"])
        return None

    async def set_repeat(
        self, *, external_id: str, external_url: str | None, phrase: str | None
    ) -> None:
        """Make the task repeat (``phrase`` such as "every week") or stop repeating (None).

        Todoist owns the repeat: completing the task moves its date. Stopping keeps the current
        date and drops the recurrence, so the task is not left without a date.
        """
        await self._ensure_open()
        if phrase is not None:
            await self._run_command("item_update", {"id": external_id, "due": {"string": phrase}})
            return
        due = (await self._fetch_task(external_id)).get("due")
        if not (isinstance(due, dict) and due.get("is_recurring") and due.get("date")):
            return
        await self._run_command(
            "item_update", {"id": external_id, "due": {"date": str(due["date"])}}
        )

    async def add_comment(
        self, *, external_id: str, external_url: str | None, body: str
    ) -> Comment:
        """Add a comment to the Todoist task; Todoist answers the comment it created."""
        if not body or not body.strip():
            raise ValidationError(field="body", reason="comment body must not be empty")
        await self._ensure_open()
        payload: dict[str, Any] = {"task_id": external_id, "content": _comment_text(body)}
        if notify := _notify_ids(body):
            payload["uids_to_notify"] = notify
        resp = await self._client.request("POST", "/api/v1/comments", json=payload)
        self._client.require_ok(resp, "todoist comment")
        created = self._client.parse_json(resp, expect=(200, 201), what="comment")
        if not isinstance(created, dict):
            raise AdapterError(backend=TODOIST_SPEC.name, message="comment: expected an object")
        try:
            people = await self._people_names()
        except AdapterError:
            # The comment is already posted: name its author by id rather than fail the call.
            logger.warning("todoist_comment_author_lookup_failed", exc_info=True)
            people = {}
        return _comment(created, people)

    async def set_assignee(
        self, *, external_id: str, external_url: str | None, assignee: str | None
    ) -> None:
        """Set ``responsible_uid`` on the task. ``assignee`` is a Todoist user id
        (numeric string). ``None`` or empty clears it.

        Todoist only allows assignment within shared projects — POSTing a uid
        from a private project returns 4xx, which surfaces as AdapterError.
        """
        uid = (assignee or "").strip() or None
        await self._ensure_open()
        resp = await self._client.request(
            "POST",
            f"/api/v1/tasks/{external_id}",
            json={"responsible_uid": uid},
        )
        self._client.require_ok(resp, "todoist assignee update")

    async def add_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Append a label to the Todoist task (additive: keeps the existing labels)."""
        await self._labels.add(external_id, label)

    async def remove_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Remove a label from the Todoist task. No-op if absent."""
        await self._labels.remove(external_id, label)

    async def _read_task_labels(self, task_id: str) -> list[str]:
        resp = await self._client.request("GET", f"/api/v1/tasks/{task_id}")
        self._client.require_ok(resp, "todoist task fetch")
        body = self._client.parse_json(resp, what="todoist task fetch")
        labels = body.get("labels") if isinstance(body, dict) else None
        return [str(x) for x in labels] if isinstance(labels, list) else []

    async def _write_task_labels(self, task_id: str, labels: list[str]) -> None:
        resp = await self._client.request(
            "POST", f"/api/v1/tasks/{task_id}", json={"labels": labels}
        )
        self._client.require_ok(resp, "todoist label update")

    async def _fetch_task(self, external_id: str) -> dict[str, Any]:
        resp = await self._client.request("GET", f"/api/v1/tasks/{external_id}")
        task: dict[str, Any] = self._client.parse_json(
            resp,
            what="task fetch",
            status_map={404: NotFoundError(f"todoist task not found: {external_id}")},
        )
        return task

    async def _run_command(self, kind: str, args: dict[str, Any]) -> None:
        """Run one sync API command; a missing object or a rejected argument is the caller's."""
        command_id = str(uuid.uuid4())
        body = await self._client.sync(commands=[{"type": kind, "uuid": command_id, "args": args}])
        status = (body.get("sync_status") or {}).get(command_id)
        if status == "ok":
            return
        code = status.get("error_code") if isinstance(status, dict) else None
        reason = str(status.get("error") or "") if isinstance(status, dict) else ""
        if code in _NOT_FOUND_CODES:
            raise NotFoundError(f"todoist {kind}: {reason}")
        if code in _INVALID_ARGUMENT_CODES:
            raise ValidationError(field="payload", reason=f"todoist {kind}: {reason}")
        raise AdapterError(backend=_BACKEND, message=f"todoist {kind} failed: {status!r}")

    async def close(self) -> None:
        """Close the underlying API client. Called by AggregatorService.rebuild_source on swap."""
        await self._client.close()

    # Internal helpers ---------------------------------------------------

    async def _ensure_open(self) -> None:
        await self._client.ensure_open()

    async def _upsert_task(self, task: dict[str, Any], identity: str | None) -> None:
        # One transaction a task, so a crash never leaves it without its labels or relations.
        async with self._store.transaction():
            await self._store_task(task, identity)

    async def _store_task(self, task: dict[str, Any], identity: str | None) -> None:
        external_id = str(task["id"])
        item_id = await resolve_or_mint(self._store, external_id)
        assigned = _assigned_to_identity(task, identity)
        td_project_id = task.get("project_id")
        project_id = self._project_id_map.get(str(td_project_id)) if td_project_id else None
        meta = _extract_task_metadata(task)
        uid = task.get("responsible_uid")
        if uid:
            # The assignee lives in the cached payload like every source's; the next sync keeps it.
            names = self._people or {}
            person = Person(display_name=names.get(str(uid)), unique_name=str(uid))
            meta.update(ItemMeta(assignee=person).payload())
        done = _is_done(task)
        done_at = parse_iso(task.get("completed_at")) if done else None
        if done and done_at is None:
            # Keep the completion time already recorded rather than clearing it.
            existing = await self._store.item_by_external(external_id)
            done_at = parse_iso(existing.get("done_at")) if existing else None
        item_id = await self._store.upsert_item(
            id=item_id,
            external_id=external_id,
            external_url=task_url(external_id),
            title=str(task.get("content") or ""),
            body=str(task.get("description") or ""),
            is_task=True,
            done=done,
            done_at=done_at,
            due_at=_due_at(task, self._zone),
            project_id=project_id,
            assigned_to_me=assigned,
            created_at=parse_iso(task.get("added_at")),
            updated_at=parse_iso(task.get("updated_at")),
            raw_payload=json.dumps(meta) if meta else None,
        )
        await self._sync_task_labels(item_id, task.get("labels") or [])
        await apply_relations(self._store, item_id, _extract_relations(task))

    async def list_comments(
        self, *, external_id: str, external_url: str | None, limit: int
    ) -> list[Comment]:
        """The newest ``limit`` task comments, oldest first, authors by name.

        ``GET /api/v1/comments?task_id=`` lists oldest first by cursor, so the thread is paged
        (200 a page) and only its tail kept.
        """
        await self._ensure_open()
        limit = max(1, min(limit, 100))
        tail: deque[dict[str, Any]] = deque(maxlen=limit)

        async def fetch(cursor: str | None) -> tuple[list[dict[str, Any]], str | None]:
            params: dict[str, Any] = {"task_id": external_id, "limit": _COMMENT_PAGE}
            if cursor:
                params["cursor"] = cursor
            resp = await self._client.request("GET", "/api/v1/comments", params=params)
            body = self._client.parse_json(
                resp,
                what="comments",
                status_map={404: NotFoundError(f"todoist task not found: {external_id}")},
            )
            found = [
                c
                for c in body.get("results", [])
                if isinstance(c, dict) and not c.get("is_deleted")
            ]
            return found, body.get("next_cursor") or None

        async for page in follow_cursor(fetch, backend=self.name, what="comments"):
            tail.extend(page)
        people = await self._people_names()
        return [_comment(c, people) for c in tail]

    async def list_people(self, *, project_external_id: str) -> list[ProjectPerson]:
        """The project's collaborators (``GET /api/v1/projects/{id}/collaborators``).

        A project nobody shares lists no one, and Todoist assigns only in shared projects.
        """
        await self._ensure_open()

        async def fetch(cursor: str | None) -> tuple[list[ProjectPerson], str | None]:
            params: dict[str, Any] = {"limit": 200}
            if cursor:
                params["cursor"] = cursor
            resp = await self._client.request(
                "GET", f"/api/v1/projects/{project_external_id}/collaborators", params=params
            )
            self._client.require_ok(resp, "todoist collaborators")
            body = self._client.parse_json(resp, expect=(200,), what="collaborators")
            if not isinstance(body, dict):
                raise AdapterError(backend=self.name, message="collaborators: expected an object")
            found = [
                ProjectPerson(
                    person_id=str(c["id"]),
                    display_name=str(c.get("name") or c.get("email") or c["id"]),
                    detail=str(c["email"]) if c.get("email") else None,
                )
                for c in body.get("results") or []
                if isinstance(c, dict) and c.get("id")
            ]
            return found, body.get("next_cursor") or None

        people: list[ProjectPerson] = []
        async for page in follow_cursor(fetch, backend=self.name, what="collaborators"):
            people.extend(page)
        return people

    async def _people_names(self) -> dict[str, str]:
        """User id → full name for this account and its collaborators, read once."""
        if self._people is None:
            resp = await self._client.sync(sync_token="*", resource_types=["user", "collaborators"])
            self._people = _names_of(resp)
        return self._people

    async def search_remote(self, text: str, limit: int) -> list[RemoteHit]:
        """Live keyword search with the filter ``search: <words>`` (``GET /api/v1/tasks/filter``).

        Verified against the official Python SDK and Todoist's filter help: ``query`` carries the
        filter, results come back as ``{"results": [...], "next_cursor": ...}``, and completed
        tasks and comments are not searched by filters.
        """
        await self._ensure_open()
        resp = await self._client.request(
            "GET",
            "/api/v1/tasks/filter",
            params={"query": f"search: {_filter_literal(text)}", "limit": max(1, min(limit, 200))},
        )
        body = self._client.parse_json(resp, what="task search")
        return [
            RemoteHit(
                source=self.name,
                external_id=str(task["id"]),
                title=str(task.get("content") or ""),
                url=task_url(str(task["id"])),
            )
            for task in body.get("results", [])[:limit]
        ]

    async def import_remote(self, external_id: str) -> str:
        """Fetch one task and store it like a synced one; returns its id."""
        # The id lands in the API path: anything but a Todoist id could reach another endpoint.
        if not _TASK_ID.fullmatch(external_id):
            raise ValidationError(
                field="external_id",
                reason="Use a Todoist task id, for example 6Xm5HVVgwJ3cpQ3V.",
            )
        await self._ensure_open()
        task = await self._fetch_task(external_id)
        await self._upsert_task(task, self.identity or None)
        row = await self._store.item_by_external(external_id)
        if row is None:
            raise AdapterError(backend=self.name, message=f"task {external_id} was not stored")
        return str(row["id"])

    async def _sync_task_labels(self, item_id: str, labels: list[Any]) -> None:
        """Upsert each Todoist label as a tag and link it to the item."""
        await sync_tags(self._store, item_id, [raw for raw in labels if isinstance(raw, str)])

    async def _sync_projects(self, projects: list[dict[str, Any]]) -> None:
        """Upsert each Todoist project and record the id mapping for task sync.

        Reads existing rows once per sync to recycle internal ids, then upserts
        every non-deleted project. ``self._project_id_map`` is rebuilt fresh so
        a project deleted upstream stops resolving on the next sync.
        """
        rows = await self._store.list_projects()
        by_external = {str(r["external_id"]): str(r["id"]) for r in rows}
        listed = [p for p in projects if not p.get("is_deleted") and p.get("id")]
        # Ids first, so a sub-project listed before its parent still finds it.
        fresh = {
            str(p["id"]): by_external.get(str(p["id"])) or str(new_project_id()) for p in listed
        }
        for p in listed:
            td_id = str(p["id"])
            parent = p.get("parent_id")
            await self._store.upsert_project(
                id=fresh[td_id],
                external_id=td_id,
                name=str(p.get("name") or td_id),
                parent_id=fresh.get(str(parent)) if parent else None,
                archived=bool(p.get("is_archived")),
            )
        self._project_id_map = fresh


def _is_done(task: dict[str, Any]) -> bool:
    return bool(task.get("checked") or task.get("completed_at"))


def _due_at(task: dict[str, Any], zone: ZoneInfo) -> datetime | None:
    """The task's due instant in UTC.

    A time without an offset is read in the due's own ``timezone`` when Todoist gives one,
    else in ``zone`` (the server's calendar zone); a date-only due is the start of that day
    in ``zone``, like any other plain date.
    """
    due = task.get("due")
    raw = due.get("date") if isinstance(due, dict) else None
    if not isinstance(due, dict) or not isinstance(raw, str) or not raw:
        return None
    if len(raw) == 10:
        return datetime.combine(date.fromisoformat(raw), time(), tzinfo=zone).astimezone(UTC)
    parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_due_zone(due, zone))
    return parsed.astimezone(UTC)


def _recurring_due_date(due_at: datetime, zone: ZoneInfo, *, floating: bool) -> str:
    """The inverse of ``_due_at``: local midnight is a day, a floating due stays wall time."""
    local = due_at.astimezone(zone)
    if local.time() == time():
        return local.date().isoformat()
    if floating:
        return local.strftime("%Y-%m-%dT%H:%M:%S")
    return due_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _due_zone(due: dict[str, Any], default: ZoneInfo) -> ZoneInfo:
    name = due.get("timezone")
    if not isinstance(name, str) or not name:
        return default
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise AdapterError(
            backend=_BACKEND, message=f"todoist due has an unknown timezone: {name!r}"
        ) from e


def _names_of(resp: dict[str, Any]) -> dict[str, str]:
    """User id → full name for the account and the collaborators a sync answer lists."""
    people = [resp.get("user") or {}, *(resp.get("collaborators") or [])]
    return {
        str(p["id"]): str(p["full_name"])
        for p in people
        if isinstance(p, dict) and p.get("id") and p.get("full_name")
    }


def _extract_task_metadata(task: dict[str, Any]) -> dict[str, Any]:
    """Pull display-worthy Todoist fields into a JSON-able metadata dict.

    Todoist priorities run inverted (4=highest, 1=lowest in the upstream API)
    but the UI label uses P1=most urgent. Translate at extraction so the
    template can render ``P{priority}`` consistently with Azure.
    """
    meta: dict[str, Any] = {}
    raw_pri = task.get("priority")
    if isinstance(raw_pri, int) and 1 <= raw_pri <= 4:
        # 4 → P1, 3 → P2, 2 → P3, 1 → P4
        meta["priority"] = 5 - raw_pri
    section_id = task.get("section_id")
    if isinstance(section_id, str):
        meta["section_id"] = section_id
    parent_id = task.get("parent_id")
    if isinstance(parent_id, str):
        meta["parent_task_id"] = parent_id
    due = task.get("due")
    if isinstance(due, dict) and due.get("string"):
        meta["due_string"] = due["string"]
        # The shape repeat_label reads, so a repeat still shows after a sync.
        meta["due"] = {"string": due["string"], "is_recurring": bool(due.get("is_recurring"))}
    return meta


def _extract_relations(task: dict[str, Any]) -> RelationRefs:
    """Todoist only models hierarchy: ``parent_id`` points at the parent task."""
    parent_id = task.get("parent_id")
    if not isinstance(parent_id, str) or not parent_id:
        return RelationRefs()
    return RelationRefs(
        parent=ItemRef(
            external_id=parent_id,
            title=f"Todoist task {parent_id}",
            url=task_url(str(parent_id)),
        )
    )


def _assigned_to_identity(task: dict[str, Any], identity: str | None) -> bool:
    if not identity:
        return False
    uid = task.get("responsible_uid")
    return is_assigned_to_me(identity, [uid if isinstance(uid, str) else None])


_COMMENT_PAGE = 200  # Todoist's largest page
# Filter operators, and the backslash that escapes them.
_FILTER_SYMBOLS = re.compile(r"([\\&|!(),])")


def task_url(task_id: str) -> str:
    """The web link of a task (Todoist API v1 task URL format)."""
    return f"https://app.todoist.com/app/task/{task_id}"


def _filter_literal(text: str) -> str:
    """``text`` as plain words in Todoist's filter syntax: its operators are escaped."""
    return _FILTER_SYMBOLS.sub(r"\\\1", text)


__all__ = ["TodoistSource"]


def _comment_text(body: str) -> str:
    """Todoist shows a mention as "@Name"; who to notify travels beside it (``uids_to_notify``)."""
    return replace_mentions(body, lambda m: f"@{m.name}")


def _notify_ids(body: str) -> list[int | str]:
    """The mentioned user ids; the API documents them as integers, so numeric ids are sent so."""
    ids = dict.fromkeys(m.person_id for m in find_mentions(body))
    return [int(i) if i.isdigit() else i for i in ids]


def _comment(raw: dict[str, Any], people: dict[str, str]) -> Comment:
    """One Todoist comment, as listed or as answered when created, its author by name."""
    uid = str(raw.get("posted_uid") or "")
    return Comment(
        author=people.get(uid, uid or "unknown"),
        body=str(raw.get("content") or ""),
        created_at=str(raw.get("posted_at") or ""),
    )
