"""AzureSource — single org/project SourceProvider writing into UnifiedCache.

Wraps the legacy `AzureClient` for its PAT auth, WIQL query, batch work-item
fetch, and rate-limit accounting, then maps each work item → unified
`items` row. Bypasses the legacy `_Cache` (modelled for `az_items`) and writes
straight to the unified table.

Identity matching uses `System.AssignedTo.uniqueName` against the ``upn`` credential
case-insensitively — Azure's UPN comparison is canonically case-insensitive.
Done state is detected dynamically from the Task work-item-type's "Completed"
category, falling back to the legacy hardcoded set when the probe fails.
"""

from __future__ import annotations

import html
import json
import logging
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import unquote, urlsplit

import httpx

from notesmcp.core.errors import AdapterError, ConfigError, NotFoundError, ValidationError
from notesmcp.core.ids import new_item_id
from notesmcp.core.limits import MAX_REMOTE_ATTACHMENT_BYTES
from notesmcp.core.mentions import Mention, find_mentions, mention_token, replace_mentions
from notesmcp.core.models import LinkType
from notesmcp.core.paths import API_PREFIX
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
from notesmcp.sources._budget import Checkpoint, Periodic, SyncBudget, checkpoint_instant
from notesmcp.sources._html import html_to_markdown
from notesmcp.sources._project_cache import ProjectIdCache
from notesmcp.sources._relations import ItemRef, RelationRefs, apply_relations
from notesmcp.sources.azure.client import AzureClient
from notesmcp.sources.azure.spec import AZURE_SPEC

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

_BACKEND = AZURE_SPEC.name
_DEFAULT_DONE_STATES = frozenset({"Closed", "Done", "Resolved", "Completed"})
# Azure refuses a WIQL result above 20,000 work items; a listing that hits this cap is incomplete.
_WIQL_LISTING_CAP = 20_000
_FULL_LISTING_EVERY = timedelta(hours=6)
# Newest first: the date a work item reached its done state.
_DONE_DATE_FIELDS = (
    "Microsoft.VSTS.Common.ClosedDate",
    "Microsoft.VSTS.Common.ResolvedDate",
    "Microsoft.VSTS.Common.StateChangeDate",
)

# Azure DevOps attachment URLs always include this segment followed by a GUID.
_GUID = r"[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}"
_ATTACHMENT_GUID = re.compile(rf"_apis/wit/attachments/({_GUID})")
_ATTACHMENT_ID = re.compile(_GUID)


_ATTACHMENT_QS_ALLOWED: frozenset[str] = frozenset({"fileName", "download"})


def _reject_semicolon(name: str) -> None:
    if ";" in name:
        raise ValidationError(
            field="label",
            reason="azure tags may not contain ';' (used as the separator in System.Tags)",
        )


def _rewrite_attachment_url(src: str, alt: str) -> tuple[str, str]:
    """If `src` is an Azure attachment URL, rewrite to our authenticated proxy.

    Preserves only well-known query params (``fileName``, ``download``) so a
    malicious upstream description can't reflect arbitrary attacker-controlled
    parameters into the proxy response URL.
    """
    from urllib.parse import parse_qsl, urlencode

    match = _ATTACHMENT_GUID.search(src)
    if not match:
        return src, alt
    guid = match.group(1)
    raw_qs = src.split("?", 1)[1] if "?" in src else ""
    allowed = [
        (k, v) for k, v in parse_qsl(raw_qs, keep_blank_values=False) if k in _ATTACHMENT_QS_ALLOWED
    ]
    qs = f"?{urlencode(allowed)}" if allowed else ""
    return f"{API_PREFIX}/sources/azure/attachment/{guid}{qs}", alt


def _file_name(url: str) -> str:
    for part in urlsplit(url).query.split("&"):
        if part.startswith("fileName="):
            return unquote(part.split("=", 1)[1])
    return ""


def _optional_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class AzureSource(BaseSource):
    name = AZURE_SPEC.name
    is_remote = True

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = AZURE_SPEC.credentials

    @staticmethod
    def extract_attachments(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Attached files, opened through the signed-in proxy so the PAT never reaches a browser."""
        out: list[dict[str, Any]] = []
        for relation in payload.get("relations") or []:
            if not isinstance(relation, Mapping) or relation.get("rel") != "AttachedFile":
                continue
            url = str(relation.get("url") or "")
            match = _ATTACHMENT_ID.search(urlsplit(url).path)
            if match is None:
                continue
            attrs = relation.get("attributes") or {}
            out.append(
                {
                    "name": str(attrs.get("name") or _file_name(url) or "attachment"),
                    "size": _optional_int(attrs.get("resourceSize")),
                    "href": f"{API_PREFIX}/sources/{_BACKEND}/attachment/{match.group(0).lower()}",
                    "from": _BACKEND,
                }
            )
        return out

    @staticmethod
    def check_attachment_id(attachment_id: str) -> str | None:
        """Why ``attachment_id`` is not an Azure attachment id, or None when it is one."""
        return None if _ATTACHMENT_ID.fullmatch(attachment_id) else "expected a UUID"

    @classmethod
    async def from_context(cls, ctx: ProviderContext) -> AzureSource:
        cls.CREDENTIAL_SCHEMA.validate_required(ctx.creds)
        return cls(ctx)

    def __init__(self, ctx: ProviderContext) -> None:
        self._store = ctx.store
        self._settings = ctx.settings
        self._org = ctx.cred("org")
        self._project = ctx.cred("project")
        self._upn = ctx.cred("upn")
        self._client = AzureClient(
            org=self._org,
            project=self._project,
            token=ctx.cred("token"),
            request_timeout=ctx.settings.request_timeout,
            clock=ctx.clock,
        )
        self._opened = False
        # uniqueName -> identity GUID, from the last team listing; a mention link needs the GUID.
        self._identity_ids: dict[str, str] = {}
        self._done_states: frozenset[str] = _DEFAULT_DONE_STATES
        # Write-path state: only set once the probe in _load_done_states succeeds.
        # Left None on probe failure so mark_done raises loudly instead of falling
        # back to a stale literal that may not exist in the project's process.
        self._default_done_state: str | None = None
        self._last_sync_at: datetime | None = None
        self._last_error: str | None = None
        self._prune_skipped = False
        # Deleted work items leave WIQL for the recycle bin: the bin is read on every run, and
        # the whole project listed (which also finds items purged from the bin) every few hours.
        self._full_listing = Periodic(
            ctx.store, f"{self._org}/{self._project}/full_listed_at", _FULL_LISTING_EVERY, ctx.clock
        )
        self._projects = ProjectIdCache(self._store)
        # Defense-in-depth for read-modify-write tag ops (see Todoist).
        self._tags = RemoteLabelEditor(
            read=self._read_tags,
            write=self._write_tags,
            ensure_open=self._ensure_open,
            validate=_reject_semicolon,
        )

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        budget = SyncBudget.from_settings(self._settings)
        checkpoint = Checkpoint(self._store, f"{self._org}/{self._project}")
        async with track_sync(self.name, logger) as state:
            await self._ensure_open()
            resume_from = since.isoformat() if since is not None else await checkpoint.get()
            query = self._build_wiql(resume_from)
            ids, as_of = await self._client.wiql_as_of(
                query, top=budget.max_items, time_precision=resume_from is not None
            )
            if as_of is None:
                raise AdapterError(backend=self.name, message="the WIQL result has no asOf")
            queried_at = checkpoint_instant(as_of)
            position = {wid: n for n, wid in enumerate(ids)}
            # A full result means the project has more changes beyond this run's cap.
            more = len(ids) >= budget.max_items
            fetched = 0
            safe_position, safe_changed = -1, None
            async for batch in self._client.iter_work_items(ids):
                # One transaction a batch; the checkpoint moves after it commits.
                async with self._store.transaction():
                    for wi in batch:
                        await self._store_workitem(wi, identity)
                state.upserted += len(batch)
                for wi in batch:
                    # Unchanged since the query, its date is still its place in the query order;
                    # an item edited since then carries a later date than the ones not yet read.
                    changed = str(wi["fields"].get("System.ChangedDate") or "")
                    at = position.get(int(wi["id"]), -1)
                    if changed and at > safe_position and checkpoint_instant(changed) <= queried_at:
                        safe_position, safe_changed = at, changed
                fetched += len(batch)
                if since is None and safe_changed is not None:
                    await checkpoint.advance(safe_changed)
                budget.spend(len(batch))
                if budget.exhausted and fetched < len(ids):
                    more = True
                    break
            state.partial = more
            if not state.partial:  # a run cut short by its budget stays bounded and prunes nothing
                state.deleted += await self._remove_deleted_workitems()
        if state.synced_at is not None:
            self._last_sync_at = state.synced_at
        self._last_error = state.last_error
        return state.result

    def rate_limited_client(self) -> RateLimitedClient:
        return self._client

    def status_warnings(self) -> tuple[str, ...]:
        return (
            (
                f"deleted work items were not removed: the project lists "
                f"{_WIQL_LISTING_CAP}+ work items, above Azure's query cap",
            )
            if self._prune_skipped
            else ()
        )

    @property
    def identity(self) -> str:
        return self._upn

    async def backend_info(self) -> dict[str, object]:
        return {
            "backend": self.name,
            "identity": {"org": self._org, "project": self._project},
            "is_remote": True,
        }

    async def health_check(self) -> HealthCheck:
        t0 = datetime.now(UTC)
        try:
            await self._ensure_open()
            resp = await self._client.get("/wit/fields")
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
        """Set System.State to the discovered Completed state (prefers 'Closed')."""
        await self._ensure_open()
        if self._default_done_state is None:
            raise ConfigError("azure: no Completed state discovered for Task work-item-type")
        await self._patch_workitem(
            external_id,
            [
                {
                    "op": "add",
                    "path": "/fields/System.State",
                    "value": self._default_done_state,
                }
            ],
        )

    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None:
        """Set Microsoft.VSTS.Scheduling.DueDate (None to clear)."""
        op = "add" if due_at is not None else "remove"
        patch: dict[str, Any] = {
            "op": op,
            "path": "/fields/Microsoft.VSTS.Scheduling.DueDate",
        }
        if due_at is not None:
            patch["value"] = due_at.isoformat()
        await self._patch_workitem(external_id, [patch])

    async def add_comment(
        self, *, external_id: str, external_url: str | None, body: str
    ) -> Comment:
        """Append a discussion comment to the Azure DevOps work item and return it.

        Uses the Comments REST API (7.1-preview.4), which answers the comment it created. The
        work-item comment lands in the History tab and triggers default notifications.
        """
        if not body or not body.strip():
            raise ValidationError(field="body", reason="comment body must not be empty")
        await self._ensure_open()
        # Comments API lives on a different api-version channel than the rest of
        # the work-item REST surface; pass it via params so the client's default
        # api-version doesn't double-up in the query string.
        resp = await self._client.post_json(
            f"/wit/workItems/{external_id}/comments",
            json={"text": await self._mention_links(body)},
            params={"api-version": "7.1-preview.4"},
        )
        self._client.require_ok(resp, "azure comment")
        created = self._client.parse_json(resp, expect=(200, 201), what="comment")
        if not isinstance(created, dict):
            raise AdapterError(backend=self.name, message="comment: expected an object")
        return _comment(created, self._identity_ids)

    async def set_assignee(
        self, *, external_id: str, external_url: str | None, assignee: str | None
    ) -> None:
        """Set System.AssignedTo. Value is the user's email / UPN; empty clears."""
        value = (assignee or "").strip()
        op = "add" if value else "remove"
        patch: dict[str, Any] = {"op": op, "path": "/fields/System.AssignedTo"}
        if value:
            patch["value"] = value
        await self._patch_workitem(external_id, [patch])

    async def set_remote_status(
        self, *, external_id: str, external_url: str | None, status: str
    ) -> None:
        """Set System.State to an arbitrary process-template value.

        Azure exposes a per-work-item-type state machine — caller passes the
        exact string (``Active``, ``Resolved``, ``Closed``, ``New``, etc.).
        The remote validates against the process template and rejects unknown
        values with 400, which surfaces as AdapterError.
        """
        value = (status or "").strip()
        if not value:
            raise ValidationError(field="status", reason="status must not be empty")
        await self._patch_workitem(
            external_id,
            [{"op": "add", "path": "/fields/System.State", "value": value}],
        )

    async def add_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Add a tag to System.Tags. Idempotent: does not duplicate."""
        await self._tags.add(external_id, label)

    async def remove_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Remove a tag from System.Tags. No-op if absent."""
        await self._tags.remove(external_id, label)

    async def _write_tags(self, external_id: str, tags: list[str]) -> None:
        if tags:
            ops = [{"op": "add", "path": "/fields/System.Tags", "value": "; ".join(tags)}]
        else:
            ops = [{"op": "remove", "path": "/fields/System.Tags"}]
        await self._patch_workitem(external_id, ops)

    async def _read_tags(self, external_id: str) -> list[str]:
        await self._ensure_open()
        resp = await self._client.get(
            f"/wit/workitems/{external_id}", params={"fields": "System.Tags"}
        )
        body = self._client.parse_json(resp, what="azure work item fetch")
        fields = (body.get("fields") if isinstance(body, dict) else None) or {}
        raw = fields.get("System.Tags") or ""
        return [t.strip() for t in str(raw).split(";") if t.strip()]

    async def close(self) -> None:
        """Close the underlying API client. Called by AggregatorService.rebuild_source on swap."""
        await self._client.close()

    async def fetch_attachment(self, attachment_id: str) -> tuple[bytes, str]:
        """Download an Azure DevOps work-item attachment with the configured PAT.

        Returns ``(content, content_type)``. Used by the web layer's
        ``/api/v1/sources/azure/attachment/{id}`` proxy so embedded images in
        work-item descriptions render in the browser despite requiring auth.
        """
        if not _ATTACHMENT_ID.fullmatch(attachment_id):
            raise ValidationError(field="attachment_id", reason="must be an attachment GUID")
        await self._ensure_open()
        return await self._client.download_attachment(
            attachment_id, max_bytes=MAX_REMOTE_ATTACHMENT_BYTES
        )

    async def _patch_workitem(self, external_id: str, ops: list[dict[str, Any]]) -> None:
        await self._ensure_open()
        resp = await self._client.patch_json_patch(f"/wit/workitems/{external_id}", ops=ops)
        self._client.require_ok(resp, "azure work item update")

    # Internal helpers ---------------------------------------------------

    async def _ensure_open(self) -> None:
        if self._opened:
            return
        await self._client.ensure_open()
        # Opened only once discovery answered, so a transient failure is retried next call.
        self._opened = await self._load_done_states()

    async def _load_done_states(self) -> bool:
        """Discover the Task Completed states; False when Azure did not answer (retry later)."""
        try:
            resp = await self._client.get("/wit/workitemtypes/Task/states")
        except (AdapterError, httpx.HTTPError):
            logger.warning("azure_state_discovery_failed", extra={"source": self.name})
            return False
        try:
            body = self._client.parse_json(resp, what="task state discovery")
        except AdapterError:
            logger.warning(
                "azure_state_discovery_failed",
                extra={"source": self.name, "status": resp.status_code},
            )
            return False
        value = body.get("value") if isinstance(body, dict) else None
        states = [s for s in value if isinstance(s, dict)] if isinstance(value, list) else []
        done = {s["name"] for s in states if s.get("category") == "Completed"}
        if not done:
            return True
        self._done_states = frozenset(done)
        # Prefer 'Closed' when the project's process keeps it; otherwise pick a
        # deterministic discovered state so the write path stays reproducible.
        self._default_done_state = "Closed" if "Closed" in done else sorted(done)[0]
        return True

    async def _remove_deleted_workitems(self) -> int:
        """Remove cached work items deleted in Azure; returns how many went.

        Between full listings only the recycle bin is read. A full listing (every few hours, or
        when the bin cannot be read) removes every id the project no longer lists, which also
        covers items purged from the bin; one that reaches Azure's cap may be cut short, so it
        never removes anything and is tried again on the next run.
        """
        if not await self._full_listing.due():
            try:
                binned = await self._client.recycle_bin_ids()
            except AdapterError as exc:
                # Reading the bin is a preview API and may need a permission the token lacks.
                logger.info(
                    "azure_recycle_bin_unread", extra={"source": self.name, "error": str(exc)}
                )
            else:
                return len(await self._store.remove_by_external_id(str(i) for i in binned))
        listed = await self._client.wiql(self._build_wiql(None), top=_WIQL_LISTING_CAP)
        self._prune_skipped = len(listed) >= _WIQL_LISTING_CAP
        if self._prune_skipped:
            logger.warning("azure_listing_capped", extra={"source": self.name})
            return 0
        removed = len(await self._store.remove_missing_upstream(str(i) for i in listed))
        await self._full_listing.ran()
        return removed

    def _build_wiql(self, since: str | None) -> str:
        # Mirrors the legacy adapter's query so behavior stays consistent.
        query = "SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = @project"
        if since is not None:
            query += f" AND [System.ChangedDate] >= '{since}'"
        query += " ORDER BY [System.ChangedDate] ASC"
        return query

    async def _upsert_workitem(self, wi: dict[str, Any], identity: str | None) -> None:
        # One transaction a work item, so a crash never leaves it without its tags or relations.
        async with self._store.transaction():
            await self._store_workitem(wi, identity)

    async def _store_workitem(self, wi: dict[str, Any], identity: str | None) -> None:
        az_id = int(wi["id"])
        external_id = str(az_id)
        existing = await self._store.item_by_external(external_id)
        # upsert_item answers the stored id, so a fresh id is only a proposal.
        item_id = str(existing["id"]) if existing else str(new_item_id())
        fields = wi.get("fields", {}) or {}
        state = str(fields.get("System.State") or "")
        done = state in self._done_states
        done_at = _done_at(fields, existing) if done else None
        assigned = _assigned_to_identity(fields, identity)
        # Azure descriptions are HTML; normalise to markdown so the body
        # renders consistently with every other source. Attachment URLs
        # require PAT auth so we route them through the local proxy.
        raw_body = str(fields.get("System.Description") or "")
        body = html_to_markdown(raw_body, image_resolver=_rewrite_attachment_url)
        project_id = await self._project_row_id()
        # Carry through useful upstream metadata in raw_payload so the item
        # detail view can render assignee, state, priority, work-item-type,
        # iteration/area path — fields the unified `items` schema doesn't have
        # dedicated columns for. JSON-serialised here, parsed at render time.
        meta = _extract_metadata(fields, wi)
        item_id = await self._store.upsert_item(
            id=item_id,
            external_id=external_id,
            external_url=_browser_url(self._org, self._project, az_id),
            title=str(fields.get("System.Title") or ""),
            body=body,
            is_task=True,
            done=done,
            done_at=done_at,
            due_at=parse_iso(fields.get("Microsoft.VSTS.Scheduling.DueDate")),
            project_id=project_id,
            assigned_to_me=assigned,
            created_at=parse_iso(fields.get("System.CreatedDate")),
            updated_at=parse_iso(fields.get("System.ChangedDate")),
            raw_payload=json.dumps(meta) if meta else None,
        )
        await self._sync_item_tags(item_id, str(fields.get("System.Tags") or ""))
        await apply_relations(
            self._store, item_id, _extract_relations(wi, self._org, self._project)
        )

    async def list_comments(
        self, *, external_id: str, external_url: str | None, limit: int
    ) -> list[Comment]:
        """The newest ``limit`` discussion comments (Comments API 7.1-preview.4), oldest first."""
        await self._ensure_open()
        resp = await self._client.get(
            f"/wit/workItems/{external_id}/comments",
            params={
                "api-version": "7.1-preview.4",
                "$top": max(1, min(limit, 100)),
                "order": "desc",
            },
        )
        body = self._client.parse_json(
            resp,
            what="comments",
            status_map={404: NotFoundError(f"azure work item not found: {external_id}")},
        )
        return [_comment(c, self._identity_ids) for c in reversed(body.get("comments", [])[:limit])]

    async def list_people(self, *, project_external_id: str) -> list[ProjectPerson]:
        """Members of every team in the project, once each; groups are left out."""
        await self._ensure_open()
        base = f"https://dev.azure.com/{self._org}/_apis/projects/{self._project}/teams"
        people: dict[str, ProjectPerson] = {}
        for team_id in await self._paged_ids(base):
            for member in await self._paged(f"{base}/{team_id}/members"):
                who = member.get("identity") or {}
                unique = str(who.get("uniqueName") or "")
                if not unique or who.get("isContainer") or unique in people:
                    continue
                people[unique] = ProjectPerson(
                    person_id=unique,
                    display_name=str(who.get("displayName") or unique),
                    detail=unique,
                    native_id=str(who.get("id") or "") or None,
                )
        self._identity_ids = {
            p.person_id: p.native_id for p in people.values() if p.native_id is not None
        }
        return list(people.values())

    async def _paged_ids(self, url: str) -> list[str]:
        return [str(t["id"]) for t in await self._paged(url) if t.get("id")]

    async def _paged(self, url: str) -> list[dict[str, Any]]:
        """Every entry of a ``$top``/``$skip`` list, within follow_cursor's page cap.

        A full page identical to the one before means the endpoint ignored ``$skip``; reading on
        would repeat that page forever, so it stops with an error instead.
        """
        previous: list[dict[str, Any]] | None = None

        async def fetch(cursor: str | None) -> tuple[list[dict[str, Any]], str | None]:
            nonlocal previous
            skip = int(cursor or 0)
            resp = await self._client.get(url, params={"$top": _PAGE, "$skip": skip})
            body = self._client.parse_json(resp, what="teams")
            page = [v for v in body.get("value") or [] if isinstance(v, dict)]
            if page and page == previous:
                raise AdapterError(backend=self.name, message=f"{url}: the next page repeats")
            previous = page
            return page, str(skip + len(page)) if len(page) == _PAGE else None

        found: list[dict[str, Any]] = []
        async for page in follow_cursor(fetch, backend=self.name, what=url):
            found.extend(page)
        return found

    async def _mention_links(self, text: str) -> str:
        """Stored tokens as Azure mention links, which notify the person."""
        mentioned = {m.person_id for m in find_mentions(text)}
        if mentioned - self._identity_ids.keys():
            await self.list_people(project_external_id=f"{self._org}/{self._project}")

        def render(found: Mention) -> str:
            guid = self._identity_ids.get(found.person_id)
            name = html.escape(found.name)
            if guid is None:
                return f"@{name}"
            return f'<a href="#" data-vss-mention="version:2.0,{guid}">@{name}</a>'

        return replace_mentions(text, render)

    async def search_remote(self, text: str, limit: int) -> list[RemoteHit]:
        """Live title search with WIQL ``CONTAINS``; a numeric query also matches the id."""
        await self._ensure_open()
        needle = text.replace("'", "''")
        clause = f"[System.Title] CONTAINS '{needle}'"
        if text.strip().isdigit():
            clause = f"({clause} OR [System.Id] = {int(text.strip())})"
        query = (
            "SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = @project "
            f"AND {clause} ORDER BY [System.ChangedDate] DESC"
        )
        ids = await self._client.wiql(query, top=limit)
        hits = []
        for wi in await self._client.get_work_items(ids):
            fields = wi.get("fields", {}) or {}
            az_id = int(wi["id"])
            hits.append(
                RemoteHit(
                    source=self.name,
                    external_id=str(az_id),
                    title=str(fields.get("System.Title") or ""),
                    url=_browser_url(self._org, self._project, az_id) or None,
                    state=str(fields.get("System.State") or "") or None,
                )
            )
        return hits

    async def import_remote(self, external_id: str) -> str:
        """Fetch one work item and store it like a synced item; returns its id."""
        if not external_id.isdigit():
            raise ValidationError(field="external_id", reason="expected a work-item number")
        await self._ensure_open()
        items = await self._client.get_work_items([int(external_id)])
        if not items:
            raise NotFoundError(f"azure work item not found: {external_id}")
        await self._upsert_workitem(items[0], self.identity or None)
        row = await self._store.item_by_external(external_id)
        if row is None:
            raise AdapterError(backend=self.name, message=f"work item {external_id} was not stored")
        return str(row["id"])

    async def _sync_item_tags(self, item_id: str, system_tags: str) -> None:
        """Upsert each `System.Tags` value as a tag and link it to the item.

        Azure stores tags as a semicolon-separated string. Empty pieces and
        whitespace-only values are dropped. Idempotent re-syncs are safe;
        ``add_item_tag`` is INSERT OR IGNORE and ``upsert_tag`` keys on name.
        """
        await sync_tags(self._store, item_id, system_tags.split(";"))

    async def _project_row_id(self) -> str | None:
        """Resolve the internal id of the (org, project) Project row.

        Returns ``None`` when the source isn't configured with an org/project
        pair so the caller still upserts an item without a project link.
        """
        if not self._org or not self._project:
            return None
        return await self._projects.ensure(
            external_id=f"{self._org}/{self._project}",
            display_name=self._project,
        )


_META_FIELD_MAP: dict[str, str] = {
    "System.Reason": "reason",
    "System.AreaPath": "area_path",
    "System.IterationPath": "iteration_path",
    "System.Tags": "tags",
    "Microsoft.VSTS.Common.Priority": "priority",
    "Microsoft.VSTS.Common.Severity": "severity",
    "Microsoft.VSTS.Scheduling.StoryPoints": "story_points",
    "Microsoft.VSTS.Scheduling.OriginalEstimate": "original_estimate",
    "Microsoft.VSTS.Scheduling.RemainingWork": "remaining_work",
    "Microsoft.VSTS.Scheduling.CompletedWork": "completed_work",
}


def _extract_metadata(fields: dict[str, Any], wi: dict[str, Any]) -> dict[str, Any]:
    """Pull display-worthy Azure fields into a JSON-able metadata dict.

    Only fields present on the work item are included so the resulting blob
    stays small. People fields (`System.AssignedTo`, `System.CreatedBy`,
    `System.ChangedBy`) are flattened to ``{"displayName", "uniqueName"}``
    pairs — the raw upstream object includes avatar URLs and descriptor
    strings we don't render and don't want to bloat the cache with.
    """
    assigned = fields.get("System.AssignedTo")
    meta = ItemMeta(
        state=fields.get("System.State") or None,
        item_type=fields.get("System.WorkItemType") or None,
        assignee=(
            Person(
                display_name=assigned.get("displayName"),
                unique_name=assigned.get("uniqueName"),
            )
            if isinstance(assigned, dict)
            else None
        ),
    ).payload()
    for raw_key, out_key in _META_FIELD_MAP.items():
        value = fields.get(raw_key)
        if value is None or value == "":
            continue
        meta[out_key] = value
    for raw_key, out_key in (
        ("System.CreatedBy", "created_by"),
        ("System.ChangedBy", "changed_by"),
    ):
        person = fields.get(raw_key)
        if isinstance(person, dict):
            display = person.get("displayName")
            unique = person.get("uniqueName")
            if display or unique:
                meta[out_key] = {"displayName": display, "uniqueName": unique}
    rev = wi.get("rev")
    if isinstance(rev, int):
        meta["revision"] = rev
    files = _attached_files(wi)
    if files:
        meta["relations"] = files
    return meta


def _attached_files(wi: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The work item's attached files as ``extract_attachments`` reads them: link, name and size."""
    out: list[dict[str, Any]] = []
    for relation in wi.get("relations") or []:
        if isinstance(relation, Mapping) and relation.get("rel") == "AttachedFile":
            attrs = relation.get("attributes") or {}
            out.append(
                {
                    "rel": "AttachedFile",
                    "url": relation.get("url"),
                    "attributes": {
                        "name": attrs.get("name"),
                        "resourceSize": attrs.get("resourceSize"),
                    },
                }
            )
    return out


_REL_PARENT = "System.LinkTypes.Hierarchy-Reverse"
_REL_PREDECESSOR = "System.LinkTypes.Dependency-Reverse"
_REL_SUCCESSOR = "System.LinkTypes.Dependency-Forward"
_REL_RELATED = "System.LinkTypes.Related"
_REL_DUPLICATES = frozenset(
    {"System.LinkTypes.Duplicate-Forward", "System.LinkTypes.Duplicate-Reverse"}
)


def _relation_target(relation: Mapping[str, Any], org: str, project: str) -> ItemRef | None:
    """Work-item reference from a relation, or None for non work-item links (PRs, files)."""
    url = str(relation.get("url") or "")
    match = re.search(r"/workItems/(\d+)$", url, re.IGNORECASE)
    if match is None:
        return None
    az_id = int(match.group(1))
    return ItemRef(
        external_id=str(az_id),
        title=f"Azure #{az_id}",
        url=_browser_url(org, project, az_id) or None,
    )


def _extract_relations(wi: Mapping[str, Any], org: str, project: str) -> RelationRefs:
    """Translate Azure work-item ``relations`` into hierarchy, dependency and link refs.

    Hierarchy-Reverse is the parent; Dependency-Reverse (Predecessor) blocks this item and
    Dependency-Forward (Successor) is blocked by it; Related and Duplicate become links.
    """
    parent: ItemRef | None = None
    blocked_by: set[ItemRef] = set()
    blocks: set[ItemRef] = set()
    links: set[tuple[ItemRef, LinkType]] = set()
    for relation in wi.get("relations") or []:
        target = _relation_target(relation, org, project)
        if target is None:
            continue
        rel = str(relation.get("rel") or "")
        if rel == _REL_PARENT:
            parent = target
        elif rel == _REL_PREDECESSOR:
            blocked_by.add(target)
        elif rel == _REL_SUCCESSOR:
            blocks.add(target)
        elif rel == _REL_RELATED:
            links.add((target, LinkType.RELATED_TO))
        elif rel in _REL_DUPLICATES:
            links.add((target, LinkType.DUPLICATES))
    return RelationRefs(
        parent=parent,
        blocked_by=frozenset(blocked_by),
        blocks=frozenset(blocks),
        links=frozenset(links),
    )


def _browser_url(org: str, project: str, az_id: int) -> str:
    """Build the human-facing edit URL for an Azure work item.

    The REST `url` field points at the API endpoint, which dumps JSON in a
    browser tab. The `_workitems/edit/{id}` path is what users actually open.
    """
    if not org or not project:
        return ""
    return f"https://dev.azure.com/{org}/{project}/_workitems/edit/{az_id}"


def _done_at(fields: dict[str, Any], existing: Mapping[str, Any] | None) -> datetime | None:
    """When a done work item was completed: Azure's own date, else the one already cached."""
    for field in _DONE_DATE_FIELDS:
        when = parse_iso(fields.get(field))
        if when is not None:
            return when
    if existing is not None and existing.get("done"):
        return parse_iso(existing.get("done_at"))
    return None


def _assigned_to_identity(fields: dict[str, Any], identity: str | None) -> bool:
    if not identity:
        return False
    assigned = fields.get("System.AssignedTo")
    if not isinstance(assigned, dict):
        return False
    unique = assigned.get("uniqueName")
    return is_assigned_to_me(identity, [unique if isinstance(unique, str) else None])


_BLOCK_END = re.compile(r"<br\s*/?>|</(?:p|div|li|h[1-6]|tr)>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")


_PAGE = 100
_MENTION_LINK = re.compile(
    r'<a\b[^>]*data-vss-mention="version:[\d.]+,([0-9a-fA-F-]+)"[^>]*>@?([^<]*)</a>'
)


def _comment(raw: dict[str, Any], identity_ids: Mapping[str, str]) -> Comment:
    """One work-item comment, as listed or as answered when created."""
    return Comment(
        author=str((raw.get("createdBy") or {}).get("displayName") or "unknown"),
        body=_comment_text(_mention_tokens(str(raw.get("text") or ""), identity_ids)),
        created_at=str(raw.get("createdDate") or ""),
    )


def _mention_tokens(raw: str, identity_ids: Mapping[str, str]) -> str:
    """Azure mention links back to stored tokens; an unknown identity stays as its "@Name"."""
    by_guid = {guid.lower(): unique for unique, guid in identity_ids.items()}

    def token(found: re.Match[str]) -> str:
        name = html.unescape(found.group(2)).strip()
        unique = by_guid.get(found.group(1).lower())
        try:
            return html.escape(mention_token(name, unique)) if unique else f"@{found.group(2)}"
        except ValidationError:
            return f"@{found.group(2)}"

    return _MENTION_LINK.sub(token, raw)


def _comment_text(raw: str) -> str:
    """A comment's HTML as plain text: one line a block, entities decoded."""
    text = html.unescape(_TAG.sub("", _BLOCK_END.sub("\n", raw)))
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


__all__ = ["AzureSource"]
