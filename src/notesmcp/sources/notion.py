"""NotionSource — single-database SourceProvider writing into UnifiedCache.

Wraps the legacy `_NotionClient` for its paginated database-query helper and
auth/rate-limit handling, then maps each Notion page → `UnifiedCache.upsert_item`.
Bypasses the legacy `_Cache` (which targets the now-deprecated `nt_items` table)
and writes straight to the unified `items` table.

Property names follow the legacy adapter's convention: title is the first
property whose `type == "title"` (default "Name"); `Body`, `Done`, `Due` are
hardcoded. Assignment is detected dynamically — any property whose
`type == "people"` may carry the identity, so databases that add a People
property after the fact participate without code changes; databases without
one degrade to `assigned_to_me=False`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar

import httpx

from notesmcp.adapters.notion.client import _NotionClient
from notesmcp.aggregator.provider import (
    Comment,
    HealthCheck,
    RemoteHit,
    SourceStatus,
    SyncResult,
    WebhookResult,
)
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError, ConfigError, NotFoundError, ValidationError
from notesmcp.core.ids import new_item_id
from notesmcp.core.models import SourceName
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.sources._budget import Checkpoint, SyncBudget
from notesmcp.sources._project_cache import _ProjectIdCache
from notesmcp.sources._relations import ItemRef, RelationRefs, apply_relations
from notesmcp.sources._sync_runner import track_sync
from notesmcp.sources._time import delta_seconds_to_wallclock, ms_since, parse_iso

if TYPE_CHECKING:
    from notesmcp.config import Settings

logger = logging.getLogger(__name__)

_BACKEND = SourceName.NOTION.value


class NotionSource:
    name = SourceName.NOTION.value
    is_remote = True

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = CredentialSchema(
        source="notion",
        title="Notion",
        fields=(
            CredentialField(
                key="token",
                env_var="NOTESMCP_NOTION_TOKEN",
                label="Integration token",
                kind="secret",
                required=True,
                help_text="Internal integration token from notion.so/my-integrations.",
            ),
            CredentialField(
                key="database_id",
                env_var="NOTESMCP_NOTION_DATABASE_ID",
                label="Database ID",
                kind="text",
                required=True,
            ),
            CredentialField(
                key="user_id",
                env_var="NOTESMCP_NOTION_USER_ID",
                label="Your Notion user ID",
                kind="text",
                required=True,
                help_text="Used to filter rows assigned to you.",
            ),
        ),
    )

    def __init__(self, *, cache: UnifiedCache, settings: Settings) -> None:
        self._cache = cache
        self._settings = settings
        self._token = settings.notion_token or ""
        self._user_id = settings.notion_user_id or ""
        self._database_id = settings.notion_database_id or ""
        self._client = _NotionClient(
            token=self._token,
            database_id=self._database_id,
            request_timeout=settings.notion_request_timeout,
        )
        self._opened = False
        self._title_prop: str = "Name"
        self._body_prop: str = "Body"
        self._done_prop: str = "Done"
        self._due_prop: str = "Due"
        # Conventional names; the schema-discovery in _ensure_open will
        # override these with the actual property names of the configured
        # database when matching property types are found.
        self._assignee_prop: str = "Assignee"
        self._status_prop: str = "Status"
        self._tags_prop: str = "Tags"
        # Relation properties for hierarchy / dependencies; None = not in this database.
        self._parent_prop: str | None = None
        self._blocked_by_prop: str | None = None
        self._blocking_prop: str | None = None
        self._last_sync_at: datetime | None = None
        self._last_error: str | None = None
        self._projects = _ProjectIdCache(cache=cache, source=self.name)
        # Defense-in-depth for read-modify-write tag ops (see Todoist).
        self._tags_lock = asyncio.Lock()
        # Database title resolved from /v1/databases/{id} on first open. Falls
        # back to the database id so the projects panel always shows something.
        self._database_title: str | None = None

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> NotionSource:
        cls.CREDENTIAL_SCHEMA.validate_required(creds)
        from notesmcp.config import Settings

        settings = Settings(
            notion_token=creds["token"],
            notion_database_id=creds["database_id"],
            notion_user_id=creds["user_id"],
        )
        return cls(cache=cache, settings=settings)

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        budget = SyncBudget.from_settings(self._settings)
        checkpoint = Checkpoint(self._cache, self.name)
        async with track_sync(self.name, logger) as state:
            await self._ensure_open()
            resume_from = since.isoformat() if since is not None else await checkpoint.get()
            flt = (
                {"timestamp": "last_edited_time", "last_edited_time": {"on_or_after": resume_from}}
                if resume_from
                else None
            )
            # Oldest edit first, so the checkpoint only ever moves forward over stored pages.
            sorts = [{"timestamp": "last_edited_time", "direction": "ascending"}]
            async for page_set in self._client.iter_database_pages(
                self._database_id, filter=flt, sorts=sorts
            ):
                for page in page_set:
                    await self._upsert_page(page, identity)
                    state.upserted += 1
                if page_set and since is None:
                    await checkpoint.advance(str(page_set[-1]["last_edited_time"]))
                budget.spend(len(page_set))
                if budget.exhausted:
                    state.partial = True
                    break
        if state.result.outcome == "ok":
            self._last_sync_at = datetime.now(UTC)
        self._last_error = state.last_error
        return state.result

    async def sync_status(self) -> SourceStatus:
        items_cached = await self._cache.count_items(source=self.name)
        resets_at = delta_seconds_to_wallclock(self._client.ratelimit_resets_at)
        return SourceStatus(
            name=self.name,
            last_sync_at=self._last_sync_at,
            items_cached=items_cached,
            ratelimit_remaining=self._client.ratelimit_remaining,
            ratelimit_resets_at=resets_at,
            last_error=self._last_error,
            next_retry_after=None,
        )

    @property
    def identity(self) -> str:
        return self._user_id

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
        return HealthCheck(healthy=True, latency_ms=ms_since(t0), exc_class=None)

    # Remote writes ------------------------------------------------------

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        """Set the Notion page's "Done" checkbox property to True."""
        await self._patch_done(external_id, True)

    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None:
        """Set the Notion page's "Done" checkbox property to False."""
        await self._patch_done(external_id, False)

    async def set_body(self, *, external_id: str, external_url: str | None, body: str) -> None:
        """Update the page's first rich_text property (discovered from schema)."""
        await self._ensure_open()
        payload = {
            "properties": {
                self._body_prop: {
                    "rich_text": [{"type": "text", "text": {"content": body}}],
                }
            }
        }
        await self._patch_page(external_id, payload, hint_property=self._body_prop)

    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None:
        """Update the page's first date property (discovered; None to clear)."""
        await self._ensure_open()
        date_value: dict[str, Any] | None
        date_value = {"start": due_at.isoformat()} if due_at is not None else None
        payload = {"properties": {self._due_prop: {"date": date_value}}}
        await self._patch_page(external_id, payload)

    async def add_comment(self, *, external_id: str, external_url: str | None, body: str) -> None:
        """Append a comment to the Notion page using the Comments API."""
        if not body or not body.strip():
            raise ValidationError(field="body", reason="comment body must not be empty")
        await self._ensure_open()
        payload = {
            "parent": {"page_id": external_id},
            "rich_text": [{"type": "text", "text": {"content": body}}],
        }
        resp = await self._client.post("/v1/comments", json=payload)
        if resp.status_code >= 400:
            raise AdapterError(
                backend="notion",
                message=f"notion comment failed: {resp.status_code}",
            )

    async def set_assignee(
        self, *, external_id: str, external_url: str | None, assignee: str | None
    ) -> None:
        """Set a single person on the "Assignee" people property; empty clears.

        ``assignee`` is a Notion user id (UUID). The page's database must
        carry a property named ``Assignee`` of type ``people`` — Notion's
        property names are not first-class enums; we use a conventional name.
        """
        await self._ensure_open()
        value = (assignee or "").strip()
        people = [{"object": "user", "id": value}] if value else []
        payload = {"properties": {self._assignee_prop: {"people": people}}}
        await self._patch_page(external_id, payload, hint_property=self._assignee_prop)

    async def set_remote_status(
        self, *, external_id: str, external_url: str | None, status: str
    ) -> None:
        """Set the discovered status-shaped property to a named option.

        Notion has both ``status`` and ``select`` property types. Try
        ``status`` first; only on a 400 (property-shape mismatch) fall back
        to ``select``. Other status codes propagate immediately so genuine
        auth / not-found / server errors aren't masked.
        """
        value = (status or "").strip()
        if not value:
            raise ValidationError(field="status", reason="status must not be empty")
        await self._ensure_open()
        prop = self._status_prop
        first_code = await self._raw_patch_page(
            external_id, {"properties": {prop: {"status": {"name": value}}}}
        )
        if first_code < 400:
            return
        if first_code != 400:
            # Real error (401/403/404/5xx). Re-issue through the canonical
            # path so the operator sees the standard error message shape.
            await self._patch_page(
                external_id,
                {"properties": {prop: {"status": {"name": value}}}},
                hint_property=prop,
            )
            return
        await self._patch_page(
            external_id,
            {"properties": {prop: {"select": {"name": value}}}},
            hint_property=prop,
        )

    async def add_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Append a multi-select option to the discovered tags property.

        Read-modify-write is serialized by ``_tags_lock`` so concurrent
        adds can't interleave and lose a tag. The schema probe in
        ``_ensure_open`` runs before lock acquisition so the very first
        label op doesn't pin a slow schema fetch behind the tag lock.
        """
        name = (label or "").strip()
        if not name:
            raise ValidationError(field="label", reason="label must not be empty")
        await self._ensure_open()
        async with self._tags_lock:
            existing = await self._read_tags(external_id)
            if name in existing:
                return
            new_options = [{"name": x} for x in [*existing, name]]
            await self._patch_page(
                external_id,
                {"properties": {self._tags_prop: {"multi_select": new_options}}},
                hint_property=self._tags_prop,
            )

    async def remove_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Remove a multi-select option from the discovered tags property."""
        name = (label or "").strip()
        if not name:
            raise ValidationError(field="label", reason="label must not be empty")
        await self._ensure_open()
        async with self._tags_lock:
            existing = await self._read_tags(external_id)
            if name not in existing:
                return
            remaining = [{"name": x} for x in existing if x != name]
            await self._patch_page(
                external_id,
                {"properties": {self._tags_prop: {"multi_select": remaining}}},
                hint_property=self._tags_prop,
            )

    async def _read_tags(self, page_id: str) -> list[str]:
        await self._ensure_open()
        resp = await self._client.get(f"/v1/pages/{page_id}")
        if resp.status_code >= 400:
            raise AdapterError(
                backend="notion",
                message=f"notion page fetch failed: {resp.status_code}",
            )
        props = (resp.json() or {}).get("properties") or {}
        tags_prop = props.get(self._tags_prop) or {}
        opts = tags_prop.get("multi_select") or []
        return [str(o.get("name")) for o in opts if isinstance(o, dict) and o.get("name")]

    async def close(self) -> None:
        """Close the underlying API client. Called by AggregatorService.rebuild_source on swap."""
        await self._client.close()

    async def handle_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        secret: str | None,
    ) -> WebhookResult:
        # Notion sends webhooks via "subscriptions" (preview). When implementing,
        # follow GitHubSource.handle_webhook: verify the `X-Notion-Signature`
        # header against `secret` using HMAC-SHA256, gate on `event` shape, then
        # return a WebhookResult whose `changed_item_ids` matches the page id
        # written into `external_id` by `_upsert_page`.
        raise NotImplementedError("notion webhooks not implemented yet")

    async def _patch_done(self, external_id: str, done: bool) -> None:
        await self._ensure_open()
        payload = {"properties": {self._done_prop: {"checkbox": done}}}
        await self._patch_page(external_id, payload)

    async def _raw_patch_page(self, external_id: str, payload: dict[str, Any]) -> int:
        """Send a PATCH to a page and return the raw status code without raising.

        Used by ``set_remote_status`` to distinguish a 400 (property-shape
        mismatch — fallback acceptable) from any other non-2xx status (real
        failure — must surface). Callers handle the result themselves.
        """
        await self._ensure_open()
        resp = await self._client.patch(f"/v1/pages/{external_id}", json=payload)
        return int(resp.status_code)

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
            # Notion returns a validation_error when a property is missing from
            # the database schema. Surface a hint so the user knows what to fix.
            if resp.status_code == 400 and hint_property is not None:
                body_json: dict[str, Any] = {}
                try:
                    parsed = resp.json()
                except ValueError:
                    parsed = None
                if isinstance(parsed, dict):
                    body_json = parsed
                code = str(body_json.get("code") or "")
                detail = str(body_json.get("message") or "")
                if code == "validation_error" or hint_property in detail:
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
        await self._client.open()
        self._opened = True
        # Discover property names from the database schema so writes target
        # the user's actual properties rather than the hardcoded defaults.
        # Prefer the conventional name before falling back to first-of-type:
        # Notion does not guarantee property order, and databases with two
        # rich_text columns (e.g. "Body" + "Notes") could otherwise route
        # writes into the wrong column non-deterministically.
        resp = await self._client.get(f"/v1/databases/{self._database_id}")
        if resp.status_code == 200:
            payload = resp.json()
            props = payload.get("properties", {})
            self._title_prop = _discover_prop(props, "title", self._title_prop)
            self._body_prop = _discover_prop(props, "rich_text", self._body_prop)
            self._done_prop = _discover_prop(props, "checkbox", self._done_prop)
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
            self._tags_prop = _discover_prop(props, "multi_select", self._tags_prop)
            self._parent_prop = _relation_prop(
                props, self._settings.notion_parent_property, "Parent item"
            )
            self._blocked_by_prop = _relation_prop(
                props, self._settings.notion_blocked_by_property, "Blocked by"
            )
            self._blocking_prop = _relation_prop(
                props, self._settings.notion_blocking_property, "Blocking"
            )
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

    async def _upsert_page(self, page: dict[str, Any], identity: str | None) -> None:
        external_id = str(page["id"])
        existing = await self._cache.get_item_by_external(source=self.name, external_id=external_id)
        item_id = str(existing["id"]) if existing else str(new_item_id())
        props = page.get("properties", {}) or {}
        title = _plain_title(props.get(self._title_prop, {}))
        body = _plain_rich_text(props.get(self._body_prop, {}))
        done = bool((props.get(self._done_prop) or {}).get("checkbox"))
        due_at = _parse_due(props.get(self._due_prop, {}))
        assigned = _assigned_to_identity(props, identity)
        project_id = await self._project_row_id()
        await self._cache.upsert_item(
            id=item_id,
            source=self.name,
            external_id=external_id,
            external_url=str(page.get("url") or ""),
            title=title,
            body=body,
            is_task=True,
            done=done,
            due_at=due_at,
            project_id=project_id,
            assigned_to_me=assigned,
            archived=bool(page.get("archived")),
            created_at=parse_iso(page.get("created_time")),
            updated_at=parse_iso(page.get("last_edited_time")),
        )
        await apply_relations(
            self._cache,
            source=self.name,
            item_id=item_id,
            refs=RelationRefs(
                parent=next(iter(_relation_refs(props, self._parent_prop) or ()), None),
                parent_known=self._parent_prop is not None,
                blocked_by=_relation_refs(props, self._blocked_by_prop),
                blocks=_relation_refs(props, self._blocking_prop),
            ),
        )

    async def list_comments(
        self, *, external_id: str, external_url: str | None, limit: int
    ) -> list[Comment]:
        """Page comments (``GET /v1/comments?block_id=``); needs the comment-read capability."""
        await self._ensure_open()
        resp = await self._client.get(
            f"/v1/comments?block_id={external_id}&page_size={min(limit, 100)}"
        )
        if resp.status_code == 404:
            raise NotFoundError(f"notion page not found: {external_id}")
        if resp.status_code == 403:
            raise AdapterError(
                backend=self.name,
                message="the integration lacks the 'read comments' capability",
            )
        if resp.status_code != 200:
            raise AdapterError(backend=self.name, message=f"comments failed: {resp.status_code}")
        return [
            Comment(
                author=str(
                    (c.get("created_by") or {}).get("name")
                    or (c.get("created_by") or {}).get("id")
                    or "unknown"
                ),
                body="".join(str(t.get("plain_text") or "") for t in c.get("rich_text", [])),
                created_at=str(c.get("created_time") or ""),
            )
            for c in resp.json().get("results", [])[:limit]
        ]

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
        if resp.status_code != 200:
            raise AdapterError(backend=self.name, message=f"search failed: {resp.status_code}")
        wanted = self._database_id.replace("-", "")
        hits: list[RemoteHit] = []
        for page in resp.json().get("results", []):
            parent = page.get("parent") or {}
            if str(parent.get("database_id") or "").replace("-", "") != wanted:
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
        """Fetch one page and store it like a synced item; returns its id."""
        await self._ensure_open()
        resp = await self._client.get(f"/v1/pages/{external_id}")
        if resp.status_code == 404:
            raise NotFoundError(f"notion page not found: {external_id}")
        if resp.status_code != 200:
            raise AdapterError(backend=self.name, message=f"fetch failed: {resp.status_code}")
        await self._upsert_page(resp.json(), None)
        row = await self._cache.get_item_by_external(source=self.name, external_id=external_id)
        assert row is not None
        return str(row["id"])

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


def _discover_prop(props: dict[str, Any], prop_type: str, preferred_name: str) -> str:
    """Find a property of `prop_type`. Prefer the conventional name; else first match."""
    candidate = props.get(preferred_name)
    if isinstance(candidate, dict) and candidate.get("type") == prop_type:
        return preferred_name
    for name, spec in props.items():
        if isinstance(spec, dict) and spec.get("type") == prop_type:
            return name
    return preferred_name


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
    return "".join(_run_text(r) for r in runs)


def _plain_rich_text(prop: dict[str, Any]) -> str:
    runs = prop.get("rich_text") or []
    return "".join(_run_text(r) for r in runs)


def _run_text(run: dict[str, Any]) -> str:
    txt = run.get("plain_text")
    if txt is not None:
        return str(txt)
    return str(run.get("text", {}).get("content", ""))


def _parse_due(prop: dict[str, Any]) -> datetime | None:
    date = prop.get("date")
    if not date:
        return None
    start = date.get("start")
    return parse_iso(start) if start else None


def _assigned_to_identity(props: dict[str, Any], identity: str | None) -> bool:
    if not identity:
        return False
    for spec in props.values():
        if not isinstance(spec, dict) or spec.get("type") != "people":
            continue
        people = spec.get("people") or []
        if any(isinstance(p, dict) and p.get("id") == identity for p in people):
            return True
    return False


__all__ = ["NotionSource"]
