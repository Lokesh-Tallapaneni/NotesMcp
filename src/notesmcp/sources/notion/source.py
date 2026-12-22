"""NotionSource — single-database SourceProvider writing into UnifiedCache.

`NotionClient` (adapters.notion) supplies the paginated database query and the auth and
rate-limit handling; each page is mapped to `UnifiedCache.upsert_item`.

Property names: title is the first
property whose `type == "title"` (default "Name"); `Body` and `Due` prefer the
conventional name, then the first property of their type. Done is a checkbox
named Done/Complete/Completed or a Status property with a "Done" option or a
"Complete" group; any other checkbox never means done. Assignment is
detected dynamically — any property whose `type == "people"` may carry
the identity, so databases that add a People property after the fact
participate without code changes; databases without one degrade to
`assigned_to_me=False`.
"""

from __future__ import annotations

import json
import logging
import re
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo
from typing import TYPE_CHECKING, Any, ClassVar, Literal
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

import httpx

from notesmcp.core.errors import AdapterError, ConfigError, NotFoundError, ValidationError
from notesmcp.core.ids import new_item_id
from notesmcp.core.mentions import find_mentions, mention_token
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
    sync_tags,
)
from notesmcp.providers.sync import track_sync
from notesmcp.providers.timestamps import ms_since, parse_iso
from notesmcp.sources._budget import Checkpoint, SyncBudget, checkpoint_instant, is_after
from notesmcp.sources._project_cache import ProjectIdCache
from notesmcp.sources._relations import ItemRef, RelationRefs, apply_relations
from notesmcp.sources.notion.client import NotionClient
from notesmcp.sources.notion.settings import NotionSettings
from notesmcp.sources.notion.spec import NOTION_SPEC

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

_BACKEND = NOTION_SPEC.name
# How often an incremental run lists every page id to notice deleted ones.
_LISTING_EVERY = timedelta(hours=6)
_HEX32 = re.compile(r"[0-9a-f]{32}")
_DONE_CHECKBOX_NAMES = ("done", "complete", "completed")
_DONE_HINT = (
    "add a 'Done' checkbox, or a Status property with a 'Done' option, to the Notion database"
)


@dataclass(frozen=True, slots=True)
class _DoneProperty:
    """The database property that records completion, and how to read and write it."""

    name: str
    kind: Literal["checkbox", "status"]
    done_options: frozenset[str] = frozenset()
    done_option: str | None = None
    open_option: str | None = None

    def is_done(self, prop: Mapping[str, Any]) -> bool:
        if self.kind == "checkbox":
            return bool(prop.get("checkbox"))
        return str((prop.get("status") or {}).get("name") or "") in self.done_options

    def value(self, done: bool) -> dict[str, Any]:
        if self.kind == "checkbox":
            return {"checkbox": done}
        option = self.done_option if done else self.open_option
        if option is None:
            raise AdapterError(
                backend=_BACKEND,
                message=f"notion status {self.name!r} has no open option to reopen an item",
            )
        return {"status": {"name": option}}


def _notion_settings(ctx: ProviderContext) -> NotionSettings:
    own = ctx.settings.own
    if not isinstance(own, NotionSettings):
        raise ConfigError(f"notion settings missing from the context (got {type(own).__name__})")
    return own


class NotionSource(BaseSource):
    name = NOTION_SPEC.name
    is_remote = True

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = NOTION_SPEC.credentials

    @staticmethod
    def extract_attachments(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Files in the page's file properties; each carries its own https URL."""
        out: list[dict[str, Any]] = []
        props = payload.get("properties") or {}
        for prop in props.values() if isinstance(props, Mapping) else []:
            if not isinstance(prop, Mapping) or prop.get("type") != "files":
                continue
            for entry in prop.get("files") or []:
                kind = entry.get("type") if isinstance(entry, Mapping) else None
                url = (entry.get(kind) or {}).get("url") if kind in {"file", "external"} else None
                if url and str(url).startswith("https://"):
                    out.append(
                        {
                            "name": str(entry.get("name") or "file"),
                            "size": None,
                            "href": str(url),
                            "from": _BACKEND,
                        }
                    )
        return out

    def __init__(self, ctx: ProviderContext) -> None:
        self._store = ctx.store
        self._settings = ctx.settings
        self._own = _notion_settings(ctx)
        self._clock = ctx.clock
        self._token = ctx.cred("token")
        self._user_id = ctx.cred("user_id")
        self._database_id = ctx.cred("database_id")
        self._client = NotionClient(
            token=self._token,
            database_id=self._database_id,
            request_timeout=ctx.settings.request_timeout,
            clock=ctx.clock,
        )
        self._opened = False
        # Dates without a time are days in the server's zone, as every provider reads them.
        self._zone: tzinfo = ctx.zone
        self._title_prop: str = "Name"
        self._body_prop: str = "Body"
        self._done: _DoneProperty | None = None
        self._schema_warnings: tuple[str, ...] = ()
        self._people_warning: str | None = None
        self._due_prop: str = "Due"
        # Conventional names; the schema-discovery in _ensure_open will
        # override these with the actual property names of the configured
        # database when matching property types are found.
        self._assignee_prop: str = "Assignee"
        self._status_prop: str = "Status"
        self._status_is_select = False
        self._tags_prop: str = "Tags"
        # Relation properties for hierarchy / dependencies; None = not in this database.
        self._parent_prop: str | None = None
        self._blocked_by_prop: str | None = None
        self._blocking_prop: str | None = None
        self._last_sync_at: datetime | None = None
        self._last_error: str | None = None
        self._projects = ProjectIdCache(self._store)
        # Defense-in-depth for read-modify-write tag ops (see Todoist).
        self._tags = RemoteLabelEditor(
            read=self._read_tags, write=self._write_tags, ensure_open=self._ensure_open
        )
        self._people = RemoteLabelEditor(
            read=self._read_people, write=self._write_people, ensure_open=self._ensure_open
        )
        # Database title resolved from /v1/databases/{id} on first open. Falls
        # back to the database id so the projects panel always shows something.
        self._database_title: str | None = None

    @classmethod
    async def from_context(cls, ctx: ProviderContext) -> NotionSource:
        cls.CREDENTIAL_SCHEMA.validate_required(ctx.creds)
        return cls(ctx)

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        budget = SyncBudget.from_settings(self._settings)
        checkpoint = Checkpoint(self._store, self._database_id)
        async with track_sync(self.name, logger, clock=self._clock) as state:
            self._opened = False  # one GET a run, so a renamed or added column is seen
            await self._ensure_open()
            resume_from = since.isoformat() if since is not None else await checkpoint.get()
            flt = (
                {"timestamp": "last_edited_time", "last_edited_time": {"on_or_after": resume_from}}
                if resume_from
                else None
            )
            # Oldest edit first, so the checkpoint only ever moves forward over stored pages.
            sorts = [{"timestamp": "last_edited_time", "direction": "ascending"}]
            seen: set[str] = set()
            async for page_set in self._client.iter_database_pages(
                self._database_id, filter=flt, sorts=sorts
            ):
                # One transaction a page of results; the checkpoint moves after it commits.
                async with self._store.transaction():
                    for page in page_set:
                        await self._store_page(page, identity)
                seen.update(str(page["id"]) for page in page_set)
                state.upserted += len(page_set)
                last_edited = str(page_set[-1]["last_edited_time"]) if page_set else None
                if last_edited is not None and since is None:
                    await checkpoint.advance(last_edited)
                budget.spend(len(page_set))
                # Edit times have minute precision: stop only past the minute this run began at.
                if budget.exhausted and last_edited and is_after(last_edited, resume_from):
                    state.partial = True
                    break
            if not state.partial:  # a run cut short by its budget stays bounded and prunes nothing
                # An unfiltered run has just seen every live page; others list ids now and then.
                if flt is None:
                    state.deleted += await self._remove_unlisted(seen)
                elif await self._listing_due():
                    state.deleted += await self._remove_deleted_pages()
        if state.synced_at is not None:
            self._last_sync_at = state.synced_at
        self._last_error = state.last_error
        return state.result

    def rate_limited_client(self) -> RateLimitedClient:
        return self._client

    def status_warnings(self) -> tuple[str, ...]:
        if self._people_warning:
            return (*self._schema_warnings, self._people_warning)
        return self._schema_warnings

    async def list_people(self, *, project_external_id: str) -> list[ProjectPerson]:
        """Everyone in the workspace (Notion has no per-database members); bots are left out.

        Without the integration's "Read user information" capability Notion answers 403: the
        list is empty and the source card says what to turn on.
        """
        await self._ensure_open()

        async def fetch(cursor: str | None) -> tuple[list[ProjectPerson] | None, str | None]:
            path = "/v1/users?page_size=100" + (f"&start_cursor={quote(cursor)}" if cursor else "")
            resp = await self._client.get(path)
            if resp.status_code == 403:
                return None, None
            self._client.require_ok(resp, "notion users")
            body = self._client.parse_json(resp, expect=(200,), what="users")
            if not isinstance(body, dict):
                raise AdapterError(backend=self.name, message="users: expected an object")
            found = [_person(u) for u in body.get("results") or [] if _is_person(u)]
            return found, body.get("next_cursor") if body.get("has_more") else None

        people: list[ProjectPerson] = []
        async for page in follow_cursor(fetch, backend=self.name, what="users"):
            if page is None:
                self._people_warning = _NO_USER_ACCESS
                return []
            people.extend(page)
        self._people_warning = None
        return people

    @property
    def identity(self) -> str:
        return self._user_id

    def identity_matches(self, value: str) -> bool:
        return is_assigned_to_me(_user_key(self._user_id), [_user_key(value)])

    async def backend_info(self) -> dict[str, object]:
        return {
            "backend": self.name,
            "identity": {"database_id": self._database_id},
            "is_remote": True,
        }

    async def health_check(self) -> HealthCheck:
        t0 = datetime.now(UTC)
        try:
            await self._ensure_open()
            resp = await self._client.get("/v1/users/me")
            if resp.status_code >= 400:
                return HealthCheck(
                    healthy=False,
                    latency_ms=ms_since(t0),
                    exc_class=f"HTTP{resp.status_code}",
                )
        except (AdapterError, ConfigError, httpx.HTTPError) as e:
            return HealthCheck(
                healthy=False,
                latency_ms=ms_since(t0),
                exc_class=type(e).__name__,
            )
        return HealthCheck(
            healthy=True,
            latency_ms=ms_since(t0),
            exc_class=None,
            warnings=self._schema_warnings,
        )

    # Remote writes ------------------------------------------------------

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        """Tick the done checkbox, or set the Status to its done option."""
        await self._patch_done(external_id, True)

    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None:
        """Untick the done checkbox, or set the Status to its first to-do option."""
        await self._patch_done(external_id, False)

    async def set_body(self, *, external_id: str, external_url: str | None, body: str) -> None:
        """Update the page's first rich_text property (discovered from schema)."""
        await self._ensure_open()
        payload = {
            "properties": {
                self._body_prop: {
                    "rich_text": _rich_text(body),
                }
            }
        }
        await self._patch_page(external_id, payload, hint_property=self._body_prop)

    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None:
        """Update the page's date property (None clears); local midnight is written as a day."""
        await self._ensure_open()
        date_value: dict[str, Any] | None = None
        if due_at is not None:
            local = due_at.astimezone(self._zone)
            day = local.time() == time()
            date_value = {"start": local.date().isoformat() if day else due_at.isoformat()}
        payload = {"properties": {self._due_prop: {"date": date_value}}}
        await self._patch_page(external_id, payload)

    async def add_comment(
        self, *, external_id: str, external_url: str | None, body: str
    ) -> Comment:
        """Append a comment to the Notion page; the Comments API answers the comment object."""
        if not body or not body.strip():
            raise ValidationError(field="body", reason="comment body must not be empty")
        await self._ensure_open()
        payload = {
            "parent": {"page_id": external_id},
            "rich_text": _rich_text(body),
        }
        resp = await self._client.post("/v1/comments", json=payload)
        self._client.require_ok(resp, "notion comment")
        created = self._client.parse_json(resp, expect=(200, 201), what="comment")
        if not isinstance(created, dict):
            raise AdapterError(backend=self.name, message="comment: expected an object")
        return _comment(created)

    async def set_assignee(
        self, *, external_id: str, external_url: str | None, assignee: str | None
    ) -> None:
        """Add a person to the people property, keeping the others; empty clears everyone.

        ``assignee`` is a Notion user id (UUID). Only an explicit empty value replaces the
        list, so assigning yourself never unassigns a teammate.
        """
        value = (assignee or "").strip()
        if value:
            await self._people.add(external_id, value)
            return
        await self._ensure_open()
        await self._write_people(external_id, [])

    async def _read_people(self, page_id: str) -> list[str]:
        await self._ensure_open()
        props = await self._page_properties(page_id)
        people = (props.get(self._assignee_prop) or {}).get("people") or []
        return [str(p["id"]) for p in people if isinstance(p, dict) and p.get("id")]

    async def _write_people(self, page_id: str, ids: list[str]) -> None:
        people = [{"object": "user", "id": i} for i in ids]
        await self._patch_page(
            page_id,
            {"properties": {self._assignee_prop: {"people": people}}},
            hint_property=self._assignee_prop,
        )

    async def set_remote_status(
        self, *, external_id: str, external_url: str | None, status: str
    ) -> None:
        """Set the discovered status-shaped property (a ``status`` or a ``select``) to an option."""
        value = (status or "").strip()
        if not value:
            raise ValidationError(field="status", reason="status must not be empty")
        await self._ensure_open()
        kind = "select" if self._status_is_select else "status"
        await self._patch_page(
            external_id,
            {"properties": {self._status_prop: {kind: {"name": value}}}},
            hint_property=self._status_prop,
        )

    async def add_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Append a multi-select option to the discovered tags property."""
        await self._tags.add(external_id, label)

    async def remove_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Remove a multi-select option from the discovered tags property."""
        await self._tags.remove(external_id, label)

    async def _write_tags(self, page_id: str, names: list[str]) -> None:
        await self._patch_page(
            page_id,
            {"properties": {self._tags_prop: {"multi_select": [{"name": x} for x in names]}}},
            hint_property=self._tags_prop,
        )

    async def _read_tags(self, page_id: str) -> list[str]:
        await self._ensure_open()
        props = await self._page_properties(page_id)
        tags_prop = props.get(self._tags_prop) or {}
        return _multi_select_names(tags_prop)

    async def _page_properties(self, page_id: str) -> dict[str, Any]:
        resp = await self._client.get(f"/v1/pages/{page_id}")
        self._client.require_ok(resp, "notion page fetch")
        body = self._client.parse_json(resp, what="notion page fetch")
        props = body.get("properties") if isinstance(body, dict) else None
        return props if isinstance(props, dict) else {}

    async def close(self) -> None:
        """Close the underlying API client. Called by AggregatorService.rebuild_source on swap."""
        await self._client.close()

    async def _patch_done(self, external_id: str, done: bool) -> None:
        await self._ensure_open()
        if self._done is None:
            raise AdapterError(
                backend=_BACKEND,
                message=f"notion database has no done property: {_DONE_HINT}",
            )
        payload = {"properties": {self._done.name: self._done.value(done)}}
        await self._patch_page(external_id, payload, hint_property=self._done.name)

    async def _patch_page(
        self,
        external_id: str,
        payload: dict[str, Any],
        *,
        hint_property: str | None = None,
    ) -> None:
        await self._ensure_open()
        resp = await self._client.patch(f"/v1/pages/{external_id}", json=payload)
        if resp.status_code >= 400:
            message = f"notion page update failed: {resp.status_code}"
            # A missing property is a validation_error that names it; only then hint at it.
            if resp.status_code == 400 and hint_property is not None:
                body_json: dict[str, Any] = {}
                try:
                    parsed = resp.json()
                except ValueError:
                    parsed = None
                if isinstance(parsed, dict):
                    body_json = parsed
                detail = str(body_json.get("message") or "")
                message = f"notion page update failed: {detail or resp.status_code}"
                if hint_property in detail and "not a property" in detail:
                    message = (
                        f"notion page update failed: database may be missing a "
                        f"{hint_property!r} property — add it to the database "
                        f"schema to support this operation"
                    )
            raise AdapterError(backend=_BACKEND, message=message)

    # Internal helpers ---------------------------------------------------

    async def _ensure_open(self) -> None:
        if self._opened:
            return
        await self._client.ensure_open()
        # Discover property names from the database schema so writes target
        # the user's actual properties rather than the hardcoded defaults.
        # Prefer the conventional name before falling back to first-of-type:
        # Notion does not guarantee property order, and databases with two
        # rich_text columns (e.g. "Body" + "Notes") could otherwise route
        # writes into the wrong column non-deterministically.
        # Opened only after the schema was read, so a failed read is retried next call.
        resp = await self._client.get(f"/v1/databases/{self._database_id}")
        payload = self._client.parse_json(
            resp,
            what="database schema",
            status_map={
                404: ConfigError(
                    f"notion database {self._database_id!r} not found or not shared "
                    "with the integration"
                )
            },
        )
        if isinstance(payload, dict):
            props = payload.get("properties", {})
            self._title_prop = _discover_prop(props, "title", self._title_prop)
            self._body_prop = _discover_prop(props, "rich_text", self._body_prop)
            self._done = _discover_done(props)
            self._due_prop = _discover_prop(props, "date", self._due_prop)
            # Write-path properties for the new ops (assignee / status /
            # labels). Same conventional-name-first-then-first-of-type policy
            # so user-customised databases don't 400 with a property name the
            # operator never set. Notion has both `status` and `select` for
            # status-shaped fields; either is acceptable.
            self._assignee_prop = _discover_prop(props, "people", self._assignee_prop)
            status_match = _discover_prop(props, "status", self._status_prop)
            if status_match == self._status_prop:
                status_match = _discover_prop(props, "select", self._status_prop)
            self._status_prop = status_match
            status_spec = props.get(status_match)
            self._status_is_select = (
                isinstance(status_spec, dict) and status_spec.get("type") == "select"
            )
            self._tags_prop = _discover_prop(props, "multi_select", self._tags_prop)
            self._parent_prop = _relation_prop(props, self._own.parent_property, "Parent item")
            self._blocked_by_prop = _relation_prop(
                props, self._own.blocked_by_property, "Blocked by"
            )
            self._blocking_prop = _relation_prop(props, self._own.blocking_property, "Blocking")
            # Database title is an array of rich_text fragments; the first
            # `plain_text` is the human label. Fall back to the database id.
            title_frags = payload.get("title") or []
            if isinstance(title_frags, list):
                first = next(
                    (
                        f.get("plain_text")
                        for f in title_frags
                        if isinstance(f, dict) and f.get("plain_text")
                    ),
                    None,
                )
                if first:
                    self._database_title = str(first)
            self._schema_warnings = _schema_warnings(props, self._done)
        self._opened = True

    async def _remove_deleted_pages(self) -> int:
        """Remove cached pages the database no longer lists; returns how many went.

        A database query leaves out trashed pages, and an unfiltered one lists every live page,
        so a cached page missing from it was deleted in Notion.
        """
        listed: set[str] = set()
        async for page_set in self._client.iter_database_pages(self._database_id):
            listed.update(str(page["id"]) for page in page_set)
        return await self._remove_unlisted(listed)

    async def _remove_unlisted(self, listed: set[str]) -> int:
        """Remove cached pages missing from a complete listing and note when it was taken."""
        removed = len(await self._store.remove_missing_upstream(listed))
        await self._store.set_checkpoint(self._listed_at_key, self._clock().isoformat())
        return removed

    @property
    def _listed_at_key(self) -> str:
        return f"{self._database_id}:listed_at"

    async def _listing_due(self) -> bool:
        last = await self._store.checkpoint(self._listed_at_key)
        return last is None or self._clock() - checkpoint_instant(last) >= _LISTING_EVERY

    async def _upsert_page(self, page: dict[str, Any], identity: str | None) -> None:
        # One transaction a page, so a crash never leaves it without its labels or relations.
        async with self._store.transaction():
            await self._store_page(page, identity)

    async def _store_page(self, page: dict[str, Any], identity: str | None) -> None:
        external_id = str(page["id"])
        existing = await self._store.item_by_external(external_id)
        # upsert_item answers the stored id, so a fresh id is only a proposal.
        item_id = str(existing["id"]) if existing else str(new_item_id())
        props = page.get("properties", {}) or {}
        title = _plain_title(props.get(self._title_prop, {}))
        body = _plain_rich_text(props.get(self._body_prop, {}))
        done = self._done is not None and self._done.is_done(props.get(self._done.name) or {})
        done_at = _done_at(page, existing) if done else None
        due_at = _parse_due(props.get(self._due_prop, {}), self._zone)
        assigned = _assigned_to_identity(props, identity)
        project_id = await self._project_row_id()
        meta = _item_meta(props, self._assignee_prop, self._status_prop).payload()
        files = _file_properties(props, str(page.get("url") or ""))
        if files:
            meta["properties"] = files
        item_id = await self._store.upsert_item(
            id=item_id,
            external_id=external_id,
            external_url=str(page.get("url") or ""),
            title=title,
            body=body,
            is_task=True,
            done=done,
            done_at=done_at,
            due_at=due_at,
            project_id=project_id,
            assigned_to_me=assigned,
            archived=bool(page.get("archived")),
            created_at=parse_iso(page.get("created_time")),
            updated_at=parse_iso(page.get("last_edited_time")),
            raw_payload=json.dumps(meta) if meta else None,
        )
        await sync_tags(self._store, item_id, _multi_select_names(props.get(self._tags_prop) or {}))
        await apply_relations(
            self._store,
            item_id,
            RelationRefs(
                parent=next(iter(_relation_refs(props, self._parent_prop) or ()), None),
                parent_known=self._parent_prop is not None,
                blocked_by=_relation_refs(props, self._blocked_by_prop),
                blocks=_relation_refs(props, self._blocking_prop),
            ),
        )

    async def list_comments(
        self, *, external_id: str, external_url: str | None, limit: int
    ) -> list[Comment]:
        """The newest ``limit`` page comments, oldest first; needs the comment-read capability.

        Notion lists comments oldest first with no reverse order, so the thread is paged
        (``GET /v1/comments?block_id=``, 100 a page) and only its tail kept.
        """
        await self._ensure_open()
        limit = max(1, min(limit, 100))
        tail: deque[dict[str, Any]] = deque(maxlen=limit)

        async def fetch(cursor: str | None) -> tuple[list[dict[str, Any]], str | None]:
            params = {"block_id": external_id, "page_size": "100"}
            if cursor:
                params["start_cursor"] = cursor
            resp = await self._client.get(f"/v1/comments?{urlencode(params)}")
            body = self._client.parse_json(
                resp,
                what="comments",
                status_map={
                    404: NotFoundError(f"notion page not found: {external_id}"),
                    403: AdapterError(
                        backend=self.name,
                        message="the integration lacks the 'read comments' capability",
                    ),
                },
            )
            found = [c for c in body.get("results", []) if isinstance(c, dict)]
            return found, body.get("next_cursor") if body.get("has_more") else None

        async for page in follow_cursor(fetch, backend=self.name, what="comments"):
            tail.extend(page)
        return [_comment(c) for c in tail]

    async def search_remote(self, text: str, limit: int) -> list[RemoteHit]:
        """Live title search (``POST /v1/search``), keeping pages of the configured database."""
        await self._ensure_open()
        resp = await self._client.post(
            "/v1/search",
            json={
                "query": text,
                "filter": {"property": "object", "value": "page"},
                "page_size": min(100, max(limit * 4, 25)),  # search is workspace-wide: overfetch
            },
        )
        body = self._client.parse_json(resp, what="search")
        hits: list[RemoteHit] = []
        for page in body.get("results", []):
            if not self._in_database(page):
                continue
            props = page.get("properties") or {}
            hits.append(
                RemoteHit(
                    source=self.name,
                    external_id=str(page["id"]),
                    title=_plain_title(props.get(self._title_prop, {})),
                    url=str(page.get("url") or "") or None,
                )
            )
            if len(hits) >= limit:
                break
        return hits

    async def import_remote(self, external_id: str) -> str:
        """Fetch one page of the configured database and store it like a synced item."""
        page_id = _page_uuid(external_id)
        await self._ensure_open()
        resp = await self._client.get(f"/v1/pages/{page_id}")
        page = self._client.parse_json(
            resp,
            what="page fetch",
            status_map={404: NotFoundError(f"notion page not found: {external_id}")},
        )
        if not isinstance(page, dict):
            raise AdapterError(backend=self.name, message="page fetch: expected an object")
        # A page outside the database would be deleted, with what was added to it, by the next sync.
        if not self._in_database(page):
            raise ValidationError(
                field="external_id",
                reason="That page is not in the Notion database this server is set up to read.",
            )
        await self._upsert_page(page, self.identity or None)
        stored = str(page.get("id") or page_id)
        row = await self._store.item_by_external(stored)
        if row is None:
            raise AdapterError(backend=self.name, message=f"page {stored} was not stored")
        return str(row["id"])

    def _in_database(self, page: Mapping[str, Any]) -> bool:
        parent = page.get("parent") or {}
        wanted = self._database_id.replace("-", "")
        return str(parent.get("database_id") or "").replace("-", "") == wanted

    async def _project_row_id(self) -> str | None:
        """Resolve the internal id of the database-as-project row.

        Returns ``None`` when the database id isn't configured. The database
        title is preferred for display, falling back to the bare database id
        when the title fetch failed.
        """
        if not self._database_id:
            return None
        return await self._projects.ensure(
            external_id=self._database_id,
            display_name=self._database_title or self._database_id,
        )


def _page_uuid(text: str) -> str:
    """A Notion page id in its dashed form; Notion URLs carry it without dashes."""
    bare = text.strip().replace("-", "").lower()
    if not _HEX32.fullmatch(bare):
        raise ValidationError(
            field="external_id",
            reason="Use a Notion page id: 32 hexadecimal characters, with or without dashes.",
        )
    return f"{bare[:8]}-{bare[8:12]}-{bare[12:16]}-{bare[16:20]}-{bare[20:]}"


def _discover_prop(props: dict[str, Any], prop_type: str, preferred_name: str) -> str:
    """Find a property of `prop_type`. Prefer the conventional name; else first match."""
    candidate = props.get(preferred_name)
    if isinstance(candidate, dict) and candidate.get("type") == prop_type:
        return preferred_name
    for name, spec in props.items():
        if isinstance(spec, dict) and spec.get("type") == prop_type:
            return name
    return preferred_name


def _discover_done(props: Mapping[str, Any]) -> _DoneProperty | None:
    """The done property: a checkbox named Done/Complete(d), else a Status with done options."""
    checkboxes = {
        name.casefold(): name
        for name, spec in props.items()
        if isinstance(spec, dict) and spec.get("type") == "checkbox"
    }
    for wanted in _DONE_CHECKBOX_NAMES:
        if wanted in checkboxes:
            return _DoneProperty(name=checkboxes[wanted], kind="checkbox")
    statuses = sorted(
        (n for n, spec in props.items() if isinstance(spec, dict) and spec.get("type") == "status"),
        key=lambda n: n != "Status",
    )
    for name in statuses:
        found = _status_done(name, props[name].get("status") or {})
        if found is not None:
            return found
    return None


def _status_done(name: str, status: Mapping[str, Any]) -> _DoneProperty | None:
    """Done options are those in the "Complete" group plus any option named "Done"."""
    by_id = {
        o.get("id"): str(o["name"])
        for o in status.get("options") or []
        if isinstance(o, dict) and o.get("name")
    }
    names = list(by_id.values())
    groups = {
        str(g.get("name") or "").casefold(): [
            by_id[i] for i in g.get("option_ids") or [] if i in by_id
        ]
        for g in status.get("groups") or []
        if isinstance(g, dict)
    }
    done = [*groups.get("complete", []), *(n for n in names if n.casefold() == "done")]
    if not done:
        return None
    open_options = groups.get("to-do") or [n for n in names if n not in done]
    return _DoneProperty(
        name=name,
        kind="status",
        done_options=frozenset(done),
        done_option=next((n for n in done if n.casefold() == "done"), done[0]),
        open_option=open_options[0] if open_options else None,
    )


def _has_type(props: Mapping[str, Any], prop_type: str) -> bool:
    return any(isinstance(s, dict) and s.get("type") == prop_type for s in props.values())


def _schema_warnings(props: Mapping[str, Any], done: _DoneProperty | None) -> tuple[str, ...]:
    """One line per column the database lacks, naming what to add."""
    warnings: list[str] = []
    if done is None:
        warnings.append(f"no done column: {_DONE_HINT}")
    if not _has_type(props, "date"):
        warnings.append("no due date column: add a Date property named 'Due'")
    if not _has_type(props, "people"):
        warnings.append("no assignee column: add a Person property named 'Assignee'")
    if not _has_type(props, "rich_text"):
        warnings.append("no body column: add a Text property named 'Body'")
    return tuple(warnings)


def _relation_prop(props: dict[str, Any], configured: str | None, conventional: str) -> str | None:
    """Name of a relation property, or None when the database has none.

    A name set in settings must exist and be a relation (misconfiguration fails loudly); the
    conventional name is used only if the database actually has it.
    """
    name = configured or conventional
    spec = props.get(name)
    if isinstance(spec, dict) and spec.get("type") == "relation":
        return name
    if configured:
        raise ConfigError(f"notion property {configured!r} is not a relation in this database")
    return None


def _relation_refs(props: dict[str, Any], prop_name: str | None) -> frozenset[ItemRef] | None:
    """Pages referenced by a relation property; None when the property is not in the schema."""
    if prop_name is None:
        return None
    prop = props.get(prop_name) or {}
    refs: set[ItemRef] = set()
    for rel in prop.get("relation") or []:
        page_id = rel.get("id") if isinstance(rel, dict) else None
        if not page_id:
            continue
        refs.add(
            ItemRef(
                external_id=str(page_id),
                title=f"Notion page {str(page_id)[:8]}",
                url=f"https://www.notion.so/{str(page_id).replace('-', '')}",
            )
        )
    return frozenset(refs)


def _plain_title(prop: dict[str, Any]) -> str:
    runs = prop.get("title") or []
    return "".join(_plain_run_text(r) for r in runs)


def _plain_rich_text(prop: dict[str, Any]) -> str:
    runs = prop.get("rich_text") or []
    return "".join(_run_text(r) for r in runs)


_NO_USER_ACCESS = (
    "Notion can't list people: give the integration 'Read user information including email "
    "addresses' to assign and mention."
)


def _is_person(user: object) -> bool:
    return isinstance(user, dict) and user.get("type") == "person" and bool(user.get("id"))


def _person(user: dict[str, Any]) -> ProjectPerson:
    email = (user.get("person") or {}).get("email")
    return ProjectPerson(
        person_id=str(user["id"]),
        display_name=str(user.get("name") or email or user["id"]),
        detail=str(email) if email else None,
    )


def _user_mention_token(run: dict[str, Any]) -> str | None:
    """A user mention run as the stored ``@[Name](person:id)`` token; None for other runs."""
    mention = run.get("mention") or {}
    if run.get("type") != "mention" or mention.get("type") != "user":
        return None
    user_id = str((mention.get("user") or {}).get("id") or "")
    name = str(run.get("plain_text") or "").removeprefix("@")
    try:
        return mention_token(name, user_id)
    except ValidationError:
        return None


def _run_text(run: dict[str, Any]) -> str:
    """A body or comment run: a user mention becomes its token, anything else its text."""
    token = _user_mention_token(run)
    return token if token is not None else _plain_run_text(run)


def _plain_run_text(run: dict[str, Any]) -> str:
    txt = run.get("plain_text")
    if txt is not None:
        return str(txt)
    return str(run.get("text", {}).get("content", ""))


_TEXT_CHUNK = 2000  # Notion refuses a text object whose content is longer


def _text_runs(text: str) -> list[dict[str, Any]]:
    chunks = [text[i : i + _TEXT_CHUNK] for i in range(0, len(text), _TEXT_CHUNK)]
    return [{"type": "text", "text": {"content": chunk}} for chunk in chunks]


def _rich_text(text: str) -> list[dict[str, Any]]:
    """``text`` as rich-text objects of at most 2,000 characters each; mentions as user runs."""
    runs: list[dict[str, Any]] = []
    last = 0
    for found in find_mentions(text):
        runs.extend(_text_runs(text[last : found.start]))
        runs.append(
            {"type": "mention", "mention": {"type": "user", "user": {"id": found.person_id}}}
        )
        last = found.end
    runs.extend(_text_runs(text[last:]))
    return runs or [{"type": "text", "text": {"content": ""}}]


def _parse_due(prop: dict[str, Any], zone: tzinfo) -> datetime | None:
    """Due as an aware datetime; a date or naive time is wall time in the page zone or ``zone``."""
    date = prop.get("date")
    if not date:
        return None
    parsed = parse_iso(date.get("start"))
    if parsed is None or parsed.tzinfo is not None:
        return parsed
    page_zone = date.get("time_zone")
    return parsed.replace(tzinfo=ZoneInfo(page_zone) if page_zone else zone)


def _done_at(page: Mapping[str, Any], existing: Mapping[str, Any] | None) -> datetime | None:
    """Notion keeps no completion time: keep the cached one, else the page's last edit."""
    if existing is not None and existing.get("done") and existing.get("done_at"):
        return parse_iso(existing["done_at"])
    return parse_iso(page.get("last_edited_time"))


def _multi_select_names(prop: Mapping[str, Any]) -> list[str]:
    opts = prop.get("multi_select") or []
    return [str(o["name"]) for o in opts if isinstance(o, dict) and o.get("name")]


def _user_key(user_id: object) -> str | None:
    """A Notion user id without its dashes; the API accepts it either way."""
    return user_id.replace("-", "") if isinstance(user_id, str) else None


def _assigned_to_identity(props: dict[str, Any], identity: str | None) -> bool:
    if not identity:
        return False
    for spec in props.values():
        if not isinstance(spec, dict) or spec.get("type") != "people":
            continue
        people = spec.get("people") or []
        ids = [_user_key(p.get("id")) for p in people if isinstance(p, dict)]
        if is_assigned_to_me(_user_key(identity), ids):
            return True
    return False


def _file_properties(props: Mapping[str, Any], page_url: str) -> dict[str, Any]:
    """The page's file properties as ``extract_attachments`` reads them: names and links.

    A file uploaded to Notion has a signed link that expires within an hour, long before the
    next sync of an unedited page, so it links to its page instead; an external file keeps its own.
    """
    out: dict[str, Any] = {}
    for name, prop in props.items():
        if not isinstance(prop, Mapping) or prop.get("type") != "files":
            continue
        kept = []
        for entry in prop.get("files") or []:
            kind = entry.get("type") if isinstance(entry, Mapping) else None
            if kind in {"file", "external"}:
                link = entry.get(kind) or {}
                url = page_url if kind == "file" else link.get("url")
                kept.append({"name": entry.get("name"), "type": kind, kind: {"url": url}})
        if kept:
            out[name] = {"type": "files", "files": kept}
    return out


def _item_meta(props: Mapping[str, Any], assignee_prop: str, status_prop: str) -> ItemMeta:
    """The first person of the assignee property and the name of the status or select option."""
    people = (props.get(assignee_prop) or {}).get("people") or []
    first = next((p for p in people if isinstance(p, dict) and p.get("id")), None)
    status = props.get(status_prop) or {}
    option = status.get(status["type"]) if status.get("type") in ("status", "select") else None
    return ItemMeta(
        assignee=(
            Person(
                display_name=first.get("name") or None,
                unique_name=str((first.get("person") or {}).get("email") or first["id"]),
            )
            if first is not None
            else None
        ),
        state=str(option["name"]) if isinstance(option, dict) and option.get("name") else None,
    )


__all__ = ["NotionSource"]


def _comment(raw: dict[str, Any]) -> Comment:
    """One page comment, as listed or as answered when created."""
    author = raw.get("created_by") or {}
    return Comment(
        author=str(author.get("name") or author.get("id") or "unknown"),
        body="".join(_run_text(t) for t in raw.get("rich_text", []) if isinstance(t, dict)),
        created_at=str(raw.get("created_time") or ""),
    )
