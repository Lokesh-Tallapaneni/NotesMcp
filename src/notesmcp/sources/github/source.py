"""GitHubSource — multi-repo SourceProvider that writes issues into UnifiedCache.

Fetches paginated issues for each configured repository through the shared GitHub client and maps
each issue → `UnifiedCache.upsert_item`, writing straight to the unified `items` table rather
than the per-backend `gh_items` row shape.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import parse_qs, urlsplit

import httpx

from notesmcp.adapters.http_errors import extract_error_message
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.core.errors import AdapterError, NotFoundError, ValidationError
from notesmcp.core.mentions import replace_mentions
from notesmcp.core.models import LinkType
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.providers.base import BaseSource, RateLimitedClient
from notesmcp.providers.context import ProviderContext
from notesmcp.providers.contract import (
    Comment,
    HealthCheck,
    ProjectPerson,
    RemoteHit,
    SyncResult,
    WebhookResult,
)
from notesmcp.providers.item_meta import ItemMeta, Person
from notesmcp.providers.kit import (
    is_assigned_to_me,
    resolve_or_mint,
    sync_tags,
)
from notesmcp.providers.sync import track_sync
from notesmcp.providers.timestamps import ms_since, parse_iso
from notesmcp.sources._budget import Checkpoint, SyncBudget, checkpoint_instant, is_after
from notesmcp.sources._project_cache import ProjectIdCache
from notesmcp.sources._relations import ItemRef, RelationRefs, apply_relations
from notesmcp.sources.github.client import GitHubClient
from notesmcp.sources.github.spec import GITHUB_SPEC

if TYPE_CHECKING:
    pass

# Issue webhook actions after which the issue no longer exists under its old number.
_GONE_ACTIONS = frozenset({"deleted", "transferred"})

logger = logging.getLogger(__name__)
# How often a complete run lists every issue to find the ones GitHub no longer has.
_LISTING_EVERY = timedelta(hours=6)
_LISTED_AT_KEY = "listed_at"

_COMMENT_PAGE = 100  # GitHub's largest page
_REPO_FULL = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
# Qualifiers that choose where GitHub searches; repeated ones are ORed, so typed ones would widen
# a search past the configured owners. A quoted value counts as one; text inside other quotes
# (label:"sync repo:foo") is matched as a whole by the first branch and kept as typed.
_SCOPE_QUALIFIER = re.compile(r'"[^"]*"|(?i:(?<!\S)-?(?:repo|org|user):(?:"[^"]*"|\S*))')


def _without_scope(text: str) -> str:
    """``text`` without its scope qualifiers, quoted text left as typed."""
    kept = _SCOPE_QUALIFIER.sub(lambda m: m.group(0) if m.group(0)[0] == '"' else " ", text)
    return " ".join(kept.split())


class GitHubSource(BaseSource):
    name = GITHUB_SPEC.name
    is_remote = True
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = GITHUB_SPEC.credentials

    def __init__(self, ctx: ProviderContext) -> None:
        self._store = ctx.store
        self._settings = ctx.settings
        self._clock = ctx.clock
        self._token = ctx.cred("token")
        self._login = ctx.cred("login")
        self._owners_raw = ctx.cred("owners")
        self._client = GitHubClient(
            token=self._token, request_timeout=ctx.settings.request_timeout, clock=ctx.clock
        )
        self._last_sync_at: datetime | None = None
        self._last_error: str | None = None
        self._projects = ProjectIdCache(self._store)
        self._owner_kinds: dict[str, str] = {}
        self._synced_repos: list[str] = []
        self._failed_repos: dict[str, str] = {}

    @classmethod
    async def from_context(cls, ctx: ProviderContext) -> GitHubSource:
        cls.CREDENTIAL_SCHEMA.validate_required(ctx.creds)
        return cls(ctx)

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        """Sync every configured repository; one failing owner or repo does not stop the rest.

        Failures are named in ``last_error`` and make the run ``partial``. Only a complete run
        with no failures purges items of repositories that are no longer configured.
        """
        budget = SyncBudget.from_settings(self._settings)
        synced: list[str] = []
        failed: dict[str, str] = {}
        cut_by_budget = False
        async with track_sync(self.name, logger, clock=self._clock) as state:
            for owner_or_repo in self._parse_owners():
                if cut_by_budget:
                    break
                try:
                    repos = await self._resolve_repos(owner_or_repo)
                except AdapterError as e:
                    if self._client.rate_limit_exhausted():
                        raise
                    failed[owner_or_repo] = _describe(e)
                    continue
                for repo_full in repos:
                    # Always finish one page of work per run, so a tiny budget still progresses.
                    if budget.exhausted and budget.items > 0:
                        cut_by_budget = True  # untouched repos wait for the next run
                        break
                    try:
                        count, more = await self._sync_repo(repo_full, identity, since, budget)
                    except AdapterError as e:
                        if self._client.rate_limit_exhausted():
                            raise
                        failed[repo_full] = _describe(e)
                        continue
                    synced.append(repo_full)
                    state.upserted += count
                    cut_by_budget = cut_by_budget or more
            if failed and not synced and not cut_by_budget:
                raise AdapterError(backend=GITHUB_SPEC.name, message=_failure_summary(failed))
            state.partial = cut_by_budget
            state.skipped = bool(failed)
            # A repository that refused may still have its issues: prune only after a whole read.
            if not (state.partial or state.skipped):
                state.deleted += await self._remove_unconfigured_items()
                if await self._listing_due():
                    state.deleted += await self._remove_gone_issues(synced)
        self._synced_repos = synced
        self._failed_repos = failed
        logger.info(
            "github_repos_synced",
            extra={"source": self.name, "repos": synced, "failed": sorted(failed)},
        )
        if state.synced_at is not None:
            self._last_sync_at = state.synced_at
        self._last_error = state.last_error or (_failure_summary(failed) if failed else None)
        return state.result

    def rate_limited_client(self) -> RateLimitedClient:
        return self._client

    @property
    def identity(self) -> str:
        return self._login

    async def backend_info(self) -> dict[str, object]:
        return {
            "backend": GITHUB_SPEC.name,
            "identity": {"login": self._login},
            "is_remote": True,
            "repos_synced": list(self._synced_repos),
            "repos_failed": dict(self._failed_repos),
        }

    async def health_check(self) -> HealthCheck:
        """Check the token, then that every configured owner or repository is visible to it."""
        t0 = datetime.now(UTC)
        try:
            resp = await self._client.get("/user")
            if resp.status_code >= 400:
                return HealthCheck(
                    healthy=False,
                    latency_ms=ms_since(t0),
                    exc_class=f"HTTP{resp.status_code}",
                )
            for entry in self._parse_owners():
                path = f"/repos/{entry}" if "/" in entry else f"/users/{entry}"
                resp = await self._client.get(path)
                if resp.status_code == 404:
                    return HealthCheck(
                        healthy=False,
                        latency_ms=ms_since(t0),
                        exc_class=f"HTTP404: {entry} not found or not visible to this token",
                    )
                if resp.status_code >= 400:
                    return HealthCheck(
                        healthy=False,
                        latency_ms=ms_since(t0),
                        exc_class=f"HTTP{resp.status_code}: {entry}",
                    )
        except AdapterError as e:
            return HealthCheck(
                healthy=False,
                latency_ms=ms_since(t0),
                exc_class=type(e).__name__,
            )
        return HealthCheck(healthy=True, latency_ms=ms_since(t0), exc_class=None)

    # Webhook ------------------------------------------------------------

    async def handle_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
        secret: str | None,
    ) -> WebhookResult:
        """Verify and parse a GitHub webhook delivery.

        Adding another provider (Notion / Azure / Todoist): implement the same
        method, verify the provider's signature header, return
        ``triggered_sync=True`` only after verification succeeds, and surface
        the touched item's ``external_id`` in the format your sync writes.
        """
        # Header lookups are case-insensitive in webhook payloads but the
        # Mapping handed in may be a plain dict from a TestClient; normalise.
        lookup = {k.lower(): v for k, v in headers.items()}
        if not secret:
            return WebhookResult(
                accepted=False,
                triggered_sync=False,
                changed_item_ids=[],
                detail="webhook secret not configured; unsigned deliveries are refused",
            )
        signature = lookup.get("x-hub-signature-256", "")
        digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        # Bytes, not str: compare_digest raises TypeError on a non-ASCII str.
        if not hmac.compare_digest(signature.encode("utf-8"), f"sha256={digest}".encode("ascii")):
            return WebhookResult(
                accepted=False,
                triggered_sync=False,
                changed_item_ids=[],
                detail="signature verification failed",
            )

        event = lookup.get("x-github-event", "")
        # Pull requests are not items (sync and import read issues only).
        if event != "issues":
            return WebhookResult(
                accepted=True,
                triggered_sync=False,
                changed_item_ids=[],
                detail=f"ignored event: {event or '<missing>'}",
            )
        try:
            payload: dict[str, Any] = json.loads(body)
        except json.JSONDecodeError:
            return WebhookResult(
                accepted=False,
                triggered_sync=False,
                changed_item_ids=[],
                detail="invalid json body",
            )
        # Issue numbers are per-repo, so the composite (owner/repo#number)
        # is the cross-repo unique key that matches what `_upsert_issue` writes.
        issue_obj = payload.get("issue") or {}
        number = issue_obj.get("number") if isinstance(issue_obj, dict) else None
        repo_obj = payload.get("repository") if isinstance(payload.get("repository"), dict) else {}
        full_name = repo_obj.get("full_name") if isinstance(repo_obj, dict) else None
        if number is None or not full_name:
            return WebhookResult(
                accepted=True,
                triggered_sync=False,
                changed_item_ids=[],
                detail="missing issue number" if number is None else "missing repository",
            )
        external_id = f"{full_name}#{number}"
        action = payload.get("action") if isinstance(payload.get("action"), str) else "<unknown>"
        if event == "issues" and action in _GONE_ACTIONS:
            await self._store.remove_by_external_id([external_id])
            return WebhookResult(
                accepted=True,
                triggered_sync=False,
                changed_item_ids=[external_id],
                detail=f"event={event} action={action}: removed",
            )
        return WebhookResult(
            accepted=True,
            triggered_sync=True,
            changed_item_ids=[external_id],
            detail=f"event={event} action={action}",
        )

    # Remote writes ------------------------------------------------------

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        """Close the GitHub issue corresponding to external_id."""
        await self._patch_issue(external_id, external_url, {"state": "closed"})

    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None:
        """Reopen the GitHub issue corresponding to external_id."""
        await self._patch_issue(external_id, external_url, {"state": "open"})

    async def set_body(self, *, external_id: str, external_url: str | None, body: str) -> None:
        """Edit the body of the GitHub issue corresponding to external_id."""
        await self._patch_issue(external_id, external_url, {"body": _native_mentions(body)})

    def body_as_read_back(self, body: str) -> str:
        """GitHub keeps a mention as plain ``@login``, so that is what the cache holds too."""
        return _native_mentions(body)

    async def list_people(self, *, project_external_id: str) -> list[ProjectPerson]:
        """The repo's assignable users (``GET /repos/{owner}/{repo}/assignees``)."""
        people: list[ProjectPerson] = []
        async for page in self._client.iter_pages(
            f"/repos/{project_external_id}/assignees", params={"per_page": 100}
        ):
            people.extend(
                ProjectPerson(person_id=str(u["login"]), display_name=str(u["login"]))
                for u in page
                if isinstance(u, dict) and u.get("login")
            )
        return people

    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None:
        # GitHub issues don't carry due dates — out of scope for write-through.
        raise NotImplementedError

    async def add_comment(
        self, *, external_id: str, external_url: str | None, body: str
    ) -> Comment:
        """Append a comment to the GitHub issue; GitHub answers the comment it created."""
        if not body or not body.strip():
            raise ValidationError(field="body", reason="comment body must not be empty")
        owner, repo = _parse_owner_repo(external_url)
        number = external_id.rsplit("#", 1)[1] if "#" in external_id else external_id
        path = f"/repos/{owner}/{repo}/issues/{number}/comments"
        resp = await self._client.post(path, json={"body": _native_mentions(body)})
        _require_2xx(resp, f"github POST {path}")
        created = self._client.parse_json(resp, expect=(200, 201), what="comment")
        if not isinstance(created, dict):
            raise AdapterError(backend=GITHUB_SPEC.name, message="comment: expected an object")
        return _comment(created)

    async def set_assignee(
        self, *, external_id: str, external_url: str | None, assignee: str | None
    ) -> None:
        """Add ``assignee`` to the issue, keeping its other assignees; ``None`` clears them all.

        Adding uses ``POST /issues/{n}/assignees``, so co-assignees set on GitHub stay. Only an
        explicit ``None`` (or blank) replaces the set, with an empty list.
        """
        login = (assignee or "").strip()
        if not login:
            await self._patch_issue(external_id, external_url, {"assignees": []})
            return
        owner, repo = _parse_owner_repo(external_url)
        number = external_id.rsplit("#", 1)[1] if "#" in external_id else external_id
        await self._post(f"/repos/{owner}/{repo}/issues/{number}/assignees", {"assignees": [login]})

    async def set_remote_status(
        self, *, external_id: str, external_url: str | None, status: str
    ) -> None:
        """Refine the close reason on a GitHub issue.

        Accepted values: ``completed``, ``not_planned``, ``reopened``.
        ``reopened`` opens the issue; the others close it with the matching
        ``state_reason``. (``duplicate`` exists in GitHub's GraphQL
        ``IssueStateReason`` enum but is **not** accepted on the REST PATCH
        ``state_reason`` field as of mid-2025; rejecting here avoids a
        confusing 422 round-trip.)
        """
        value = (status or "").strip().lower()
        if value not in {"completed", "not_planned", "reopened"}:
            raise ValidationError(
                field="status",
                reason=("github status must be one of: completed, not_planned, reopened"),
            )
        if value == "reopened":
            payload: dict[str, Any] = {"state": "open", "state_reason": "reopened"}
        else:
            payload = {"state": "closed", "state_reason": value}
        await self._patch_issue(external_id, external_url, payload)

    async def add_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Add a label to the GitHub issue (additive — does not displace others)."""
        name = (label or "").strip()
        if not name:
            raise ValidationError(field="label", reason="label must not be empty")
        owner, repo = _parse_owner_repo(external_url)
        number = external_id.rsplit("#", 1)[1] if "#" in external_id else external_id
        await self._post(f"/repos/{owner}/{repo}/issues/{number}/labels", {"labels": [name]})

    async def remove_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        """Remove a single label from the GitHub issue. 404 from GitHub (label
        not on issue) is treated as success — the post-condition is the same."""
        name = (label or "").strip()
        if not name:
            raise ValidationError(field="label", reason="label must not be empty")
        owner, repo = _parse_owner_repo(external_url)
        number = external_id.rsplit("#", 1)[1] if "#" in external_id else external_id
        # GitHub URL-encodes the label name in the path.
        from urllib.parse import quote

        await self._delete(
            f"/repos/{owner}/{repo}/issues/{number}/labels/{quote(name, safe='')}",
            allow_404=True,
        )

    async def _patch_issue(
        self,
        external_id: str,
        external_url: str | None,
        payload: dict[str, Any],
    ) -> None:
        owner, repo = _parse_owner_repo(external_url)
        # Composite external_id looks like "owner/repo#42"; the API path needs
        # just the number. Fall back to the raw value for legacy bare-number ids.
        number = external_id.rsplit("#", 1)[1] if "#" in external_id else external_id
        resp = await self._client.patch(f"/repos/{owner}/{repo}/issues/{number}", json=payload)
        _require_2xx(resp, "github issue patch")

    async def _post(self, path: str, payload: dict[str, Any]) -> None:
        resp = await self._client.post(path, json=payload)
        _require_2xx(resp, f"github POST {path}")

    async def _delete(self, path: str, *, allow_404: bool = False) -> None:
        resp = await self._client.delete(path)
        if resp.status_code == 404 and allow_404:
            return
        _require_2xx(resp, f"github DELETE {path}")

    async def close(self) -> None:
        """Close the shared API client. Called by AggregatorService.rebuild_source on swap."""
        await self._client.close()

    # Internal helpers ---------------------------------------------------

    def _repo_is_configured(self, repo_full: str) -> bool:
        """Whether ``owner/repo`` sits under a configured owner or is a configured repository."""
        owner = repo_full.split("/", 1)[0].lower()
        wanted = repo_full.lower()
        return any(entry.lower() in {owner, wanted} for entry in self._parse_owners())

    def _parse_owners(self) -> list[str]:
        return [o.strip() for o in self._owners_raw.split(",") if o.strip()]

    async def _resolve_repos(self, owner_or_repo: str) -> list[str]:
        """The repositories of a configured entry, private ones included when the token sees them.

        The token's own login lists through ``/user/repos`` (owned repos), an organisation through
        ``/orgs/{org}/repos``; any other user only has the public ``/users/{owner}/repos``.
        """
        if "/" in owner_or_repo:
            return [owner_or_repo]
        params: dict[str, Any] = {"per_page": 100}
        if self._login and owner_or_repo.lower() == self._login.lower():
            path = "/user/repos"
            params["affiliation"] = "owner"
        elif await self._owner_kind(owner_or_repo) == "org":
            path = f"/orgs/{owner_or_repo}/repos"
            params["type"] = "all"
        else:
            path = f"/users/{owner_or_repo}/repos"
        body = await self._client.get_paginated(path, params=params)
        return [str(r["full_name"]) for r in body if isinstance(r, dict) and r.get("full_name")]

    async def _owner_kind(self, owner: str) -> str:
        """``org`` or ``user`` for an owner name, looked up once per process."""
        kind = self._owner_kinds.get(owner)
        if kind is None:
            resp = await self._client.get(f"/users/{owner}")
            body = self._client.parse_json(
                resp,
                what=f"owner lookup for {owner}",
                status_map={
                    404: AdapterError(
                        backend=GITHUB_SPEC.name,
                        message=f"owner {owner} not found or not visible to this token",
                    )
                },
            )
            is_org = isinstance(body, dict) and body.get("type") == "Organization"
            kind = "org" if is_org else "user"
            self._owner_kinds[owner] = kind
        return kind

    async def _remove_unconfigured_items(self) -> int:
        """Drop cached issues of repositories no longer under a configured owner or repository."""
        rows = await self._store.find_items(
            include_archived=True, include_snoozed=True, limit=NO_LIMIT
        )
        stale = {
            str(r["external_id"])
            for r in rows
            if r.get("external_id")
            and "#" in str(r["external_id"])
            and not self._repo_is_configured(str(r["external_id"]).rsplit("#", 1)[0])
        }
        return len(await self._store.remove_by_external_id(stale))

    async def _listing_due(self) -> bool:
        """Whether the last full listing is old enough; the first run only starts the clock."""
        last = await self._store.checkpoint(_LISTED_AT_KEY)
        if last is None:
            await self._store.set_checkpoint(_LISTED_AT_KEY, self._clock().isoformat())
            return False
        return self._clock() - checkpoint_instant(last) >= _LISTING_EVERY

    async def _remove_gone_issues(self, repos: list[str]) -> int:
        """Drop cached issues GitHub no longer lists: deleted, transferred, or of a renamed repo.

        Incremental runs never see an issue disappear, so every configured repository is listed
        in full now and then. A listing that fails removes nothing; the next one tries again.
        """
        listed: set[str] = set()
        try:
            for repo_full in repos:
                owner, repo = repo_full.split("/", 1)
                async for page in self._client.iter_pages(
                    f"/repos/{owner}/{repo}/issues", params={"state": "all", "per_page": 100}
                ):
                    listed.update(
                        f"{repo_full}#{issue['number']}"
                        for issue in page
                        if issue.get("pull_request") is None
                    )
        except AdapterError:
            logger.warning("github_listing_failed", exc_info=True, extra={"source": self.name})
            return 0
        await self._store.set_checkpoint(_LISTED_AT_KEY, self._clock().isoformat())
        synced = set(repos)
        rows = await self._store.find_items(
            include_archived=True, include_snoozed=True, limit=NO_LIMIT
        )
        gone = set()
        for row in rows:
            external_id = str(row.get("external_id") or "")
            repo_full = external_id.rsplit("#", 1)[0]
            if "#" not in external_id or not self._repo_is_configured(repo_full):
                continue  # unconfigured repositories are removed by their own rule
            if repo_full not in synced or external_id not in listed:
                gone.add(external_id)
        return len(await self._store.remove_by_external_id(gone))

    async def _sync_repo(
        self,
        repo_full: str,
        identity: str | None,
        since: datetime | None,
        budget: SyncBudget,
    ) -> tuple[int, bool]:
        """Stream one repo's issues oldest-change-first, checkpointing after every page.

        Pages are keyed on ``updated_at`` (each request asks ``since`` the last one seen), not
        numbered: an issue updated mid-sync moves to the end, which shifts numbered pages and
        hid the issue behind it. Page numbers step only while a whole page shares one instant.
        Returns ``(items upserted, stopped early with more to fetch)``.
        """
        owner, repo = repo_full.split("/", 1)
        path = f"/repos/{owner}/{repo}/issues"
        checkpoint = Checkpoint(self._store, repo_full)
        resume_from = since.isoformat() if since is not None else await checkpoint.get()
        cursor = resume_from
        page_no = 1
        seen: set[tuple[Any, datetime | None]] = set()
        count = 0
        while True:
            params: dict[str, Any] = {
                "state": "all",
                "per_page": 100,
                "sort": "updated",
                "direction": "asc",
            }
            if cursor is not None:
                params["since"] = cursor
            if page_no > 1:
                params["page"] = page_no
            page, next_link = await self._client.list_page(path, params=params)
            fresh = [
                issue
                for issue in page
                # ``since`` is inclusive, so the last instant's issues come back on the next page.
                if (issue.get("number"), parse_iso(issue.get("updated_at"))) not in seen
                and issue.get("pull_request") is None
            ]
            # Relations may need requests: read them all before the page's transaction opens.
            refs = [await self._issue_relations(issue, repo_full, True) for issue in fresh]
            async with self._store.transaction():
                for issue, issue_refs in zip(fresh, refs, strict=True):
                    external_id = f"{repo_full}#{issue['number']}"
                    await self._store_issue(issue, identity, repo_full, external_id, issue_refs)
            count += len(fresh)
            if not page:
                return count, False
            last_updated = str(page[-1]["updated_at"])
            last_instant = parse_iso(last_updated)
            at_last = {
                (i.get("number"), last_instant)
                for i in page
                if parse_iso(i.get("updated_at")) == last_instant
            }
            if cursor is not None and parse_iso(cursor) == last_instant:
                page_no += 1
                seen |= at_last
            else:
                cursor, page_no, seen = last_updated, 1, at_last
            if since is None:
                await checkpoint.advance(last_updated)
            budget.spend(len(page))
            if next_link is None:
                return count, False
            # ``since`` is inclusive: stop only past the instant this run began at.
            if budget.exhausted and is_after(last_updated, resume_from):
                return count, True

    async def _upsert_issue(
        self,
        issue: dict[str, Any],
        identity: str | None,
        *,
        repo_full: str | None = None,
        with_dependencies: bool = False,
    ) -> None:
        # Composite key keeps multi-repo issue numbers from colliding on the
        # cache's UNIQUE(source, external_id) constraint.
        repo_full = repo_full or _repo_full_from_html_url(str(issue.get("html_url") or ""))
        if not repo_full:
            raise AdapterError(
                backend=GITHUB_SPEC.name,
                message="cannot derive owner/repo for issue upsert",
            )
        external_id = f"{repo_full}#{issue['number']}"
        # Relations may need requests; read them before the write transaction opens.
        refs = await self._issue_relations(issue, repo_full, with_dependencies)
        # One transaction an issue, so a crash never leaves it without its labels or relations.
        async with self._store.transaction():
            await self._store_issue(issue, identity, repo_full, external_id, refs)

    async def _store_issue(
        self,
        issue: dict[str, Any],
        identity: str | None,
        repo_full: str,
        external_id: str,
        refs: RelationRefs,
    ) -> None:
        # node_id outlives owner/repo#number: a renamed or transferred repository keeps the item.
        node_id = str(issue.get("node_id") or "") or None
        item_id = await resolve_or_mint(self._store, external_id, node_id)
        assignees = issue.get("assignees") or []
        assigned = is_assigned_to_me(identity, [a.get("login") for a in assignees])
        project_id = await self._projects.ensure(external_id=repo_full, display_name=repo_full)
        meta = _extract_issue_metadata(issue)
        done = issue.get("state") == "closed"
        item_id = await self._store.upsert_item(
            id=item_id,
            external_id=external_id,
            external_url=str(issue["html_url"]),
            title=str(issue["title"]),
            body=str(issue.get("body") or ""),
            is_task=True,
            done=done,
            done_at=await self._done_at(issue, external_id) if done else None,
            project_id=project_id,
            assigned_to_me=assigned,
            created_at=parse_iso(str(issue["created_at"])),
            updated_at=parse_iso(str(issue["updated_at"])),
            raw_payload=json.dumps(meta) if meta else None,
        )
        if node_id is not None:
            await self._store.set_remote_key(item_id, node_id)
        await self._sync_issue_labels(item_id, issue.get("labels") or [])
        await apply_relations(self._store, item_id, refs)

    async def _done_at(self, issue: dict[str, Any], external_id: str) -> datetime | None:
        """GitHub's ``closed_at``; without one, the completion time already stored is kept."""
        closed_at = parse_iso(issue.get("closed_at"))
        if closed_at is not None:
            return closed_at
        row = await self._store.item_by_external(external_id)
        return parse_iso(row.get("done_at")) if row else None

    async def list_comments(
        self, *, external_id: str, external_url: str | None, limit: int
    ) -> list[Comment]:
        """The newest ``limit`` issue comments, oldest first.

        GitHub lists comments oldest first and has no reverse order, so a thread longer than one
        page is read from its last page (``Link: rel="last"``) backwards.
        """
        owner, repo = _parse_owner_repo(external_url)
        number = external_id.rsplit("#", 1)[1] if "#" in external_id else external_id
        limit = max(1, min(limit, _COMMENT_PAGE))
        path = f"/repos/{owner}/{repo}/issues/{number}/comments"
        first, page = await self._comment_page(path, owner, repo, number, page=1)
        tail: list[dict[str, Any]] = []
        while page >= 1 and len(tail) < limit:
            chunk = (
                first
                if page == 1
                else (await self._comment_page(path, owner, repo, number, page=page))[0]
            )
            tail = chunk + tail
            page -= 1
        newest = tail[-limit:]
        return [_comment(c) for c in newest]

    async def _comment_page(
        self, path: str, owner: str, repo: str, number: str, *, page: int
    ) -> tuple[list[dict[str, Any]], int]:
        """One page of comments and the number of the last page."""
        resp = await self._client.get(path, params={"per_page": _COMMENT_PAGE, "page": page})
        body = self._client.parse_json(
            resp,
            what="comments",
            status_map={404: NotFoundError(f"github issue not found: {owner}/{repo}#{number}")},
        )
        if not isinstance(body, list):
            raise AdapterError(backend=GITHUB_SPEC.name, message="comments: expected a list")
        last = parse_qs(urlsplit(resp.links.get("last", {}).get("url", "")).query).get("page")
        last_page = int(last[0]) if last and last[0].isdigit() else page
        return [c for c in body if isinstance(c, dict)], last_page

    async def search_remote(self, text: str, limit: int) -> list[RemoteHit]:
        """Live issue search (``GET /search/issues``, 30 requests/min) for the configured owners.

        ``org:`` or ``user:`` qualifies a bare owner (looked up once), ``repo:`` a full name.
        """
        owners = self._parse_owners()
        if not owners:
            return []  # nothing is configured to read, so nothing is searched
        qualifiers = []
        for owner in owners:
            if "/" in owner:
                qualifiers.append(f"repo:{owner}")
                continue
            qualifiers.append(f"{await self._owner_kind(owner)}:{owner}")
        typed = _without_scope(text)
        query = f"{typed} is:issue {' '.join(qualifiers)}".strip()
        per_page = max(1, min(limit, 100))
        resp = await self._client.get("/search/issues", params={"q": query, "per_page": per_page})
        body = self._client.parse_json(resp, what="issue search")
        items = body.get("items") if isinstance(body, dict) else None
        hits = []
        for item in items if isinstance(items, list) else []:
            repo_full = str(item.get("repository_url", "")).split("/repos/", 1)[-1]
            if not self._repo_is_configured(repo_full):
                continue  # whatever the query did, only the configured owners are answered
            hits.append(
                RemoteHit(
                    source=GITHUB_SPEC.name,
                    external_id=f"{repo_full}#{item['number']}",
                    title=str(item.get("title") or ""),
                    url=str(item["html_url"]) if item.get("html_url") else None,
                    state=str(item["state"]) if item.get("state") else None,
                )
            )
        return hits

    async def import_remote(self, external_id: str) -> str:
        """Fetch one issue (``owner/repo#N``) and store it like a synced item; returns its id."""
        repo_full, _, number = external_id.partition("#")
        if not _REPO_FULL.fullmatch(repo_full) or not number.isdigit():
            raise ValidationError(
                field="external_id",
                reason="Use the form owner/repo#number, for example acme/site#42.",
            )
        if not self._repo_is_configured(repo_full):
            raise ValidationError(
                field="external_id",
                reason=f"{repo_full} is not one of the GitHub owners or repositories "
                "this server is set up to read.",
            )
        resp = await self._client.get(f"/repos/{repo_full}/issues/{number}")
        issue = self._client.parse_json(
            resp,
            what="issue fetch",
            status_map={404: NotFoundError(f"github issue not found: {external_id}")},
        )
        if not isinstance(issue, dict):
            raise AdapterError(backend=GITHUB_SPEC.name, message="issue fetch: expected an object")
        if issue.get("pull_request") is not None:
            raise ValidationError(
                field="external_id",
                reason=f"{external_id} is a pull request; only issues are read from GitHub.",
            )
        await self._upsert_issue(
            issue, self._login or None, repo_full=repo_full, with_dependencies=True
        )
        row = await self._store.item_by_external(external_id)
        if row is None:
            raise AdapterError(
                backend=GITHUB_SPEC.name, message=f"issue {external_id} was not stored"
            )
        return str(row["id"])

    async def _issue_relations(
        self, issue: dict[str, Any], repo_full: str, with_dependencies: bool
    ) -> RelationRefs:
        """Sub-issue parent, issue dependencies and "closes #N" references for one issue.

        Dependency lists cost one request each, so they are only fetched when the issue's
        ``issue_dependencies_summary`` reports a non-zero count. Without ``with_dependencies``
        (webhook path) dependencies are left as stored.
        """
        owner, repo = repo_full.split("/", 1)
        number = issue["number"]
        base = f"/repos/{owner}/{repo}/issues/{number}/dependencies"
        summary = issue.get("issue_dependencies_summary")
        summary = summary if isinstance(summary, dict) else {}
        blocked_by: frozenset[ItemRef] | None = None
        blocks: frozenset[ItemRef] | None = None
        if with_dependencies:
            blocked_by = (
                await self._dependency_refs(f"{base}/blocked_by")
                if summary.get("blocked_by")
                else frozenset()
            )
            blocks = (
                await self._dependency_refs(f"{base}/blocking")
                if summary.get("blocking")
                else frozenset()
            )
        # A reference into a repository this server does not read stays text in the body.
        links = frozenset(
            (ref, LinkType.IMPLEMENTS)
            for ref in _closing_refs(str(issue.get("body") or ""), repo_full)
            if self._repo_is_configured(ref.external_id.rsplit("#", 1)[0])
        )
        return RelationRefs(
            parent=_parent_ref(issue.get("parent_issue_url")),
            blocked_by=blocked_by,
            blocks=blocks,
            links=links,
        )

    async def _dependency_refs(self, path: str) -> frozenset[ItemRef]:
        refs: set[ItemRef] = set()
        for other in await self._client.get_paginated(path):
            repo_name = (other.get("repository") or {}).get("full_name")
            if not repo_name or "number" not in other:
                continue
            refs.add(
                ItemRef(
                    external_id=f"{repo_name}#{other['number']}",
                    title=str(other.get("title") or f"{repo_name}#{other['number']}"),
                    url=str(other["html_url"]) if other.get("html_url") else None,
                )
            )
        return frozenset(refs)

    async def _sync_issue_labels(self, item_id: str, labels: list[Any]) -> None:
        """Upsert each GitHub label as a tag and link it to the item."""
        names = [
            label["name"]
            for label in labels
            if isinstance(label, dict) and isinstance(label.get("name"), str)
        ]
        await sync_tags(self._store, item_id, names)


def _extract_issue_metadata(issue: dict[str, Any]) -> dict[str, Any]:
    """Pull display-worthy GitHub fields into a JSON-able metadata dict.

    Issues carry richer context than the unified ``items`` schema captures:
    multiple assignees, the state-reason transition, milestone, author, and
    label list. The web view surfaces these so the GitHub-source item page
    has parity with the Azure one.
    """
    state = issue.get("state")
    assignees = issue.get("assignees") or []
    logins = (
        [a.get("login") for a in assignees if isinstance(a, dict) and a.get("login")]
        if isinstance(assignees, list)
        else []
    )
    meta = ItemMeta(
        state=state if isinstance(state, str) else None,
        assignee=Person(display_name=logins[0], unique_name=logins[0]) if logins else None,
        item_type="Issue",
    ).payload()
    state_reason = issue.get("state_reason")
    if isinstance(state_reason, str) and state_reason:
        meta["reason"] = state_reason
    if len(logins) > 1:
        meta["co_assignees"] = logins[1:]
    user = issue.get("user")
    if isinstance(user, dict) and user.get("login"):
        meta["created_by"] = {"displayName": user["login"], "uniqueName": user["login"]}
    milestone = issue.get("milestone")
    if isinstance(milestone, dict) and milestone.get("title"):
        meta["milestone"] = milestone["title"]
    comments = issue.get("comments")
    if isinstance(comments, int):
        meta["comments"] = comments
    return meta


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _failure_summary(failed: Mapping[str, str]) -> str:
    """One line naming every owner or repository that failed and why."""
    return "; ".join(f"{name}: {why}" for name, why in sorted(failed.items()))


def _require_2xx(resp: httpx.Response, what: str) -> None:
    """A write succeeded only on 2xx; a 3xx (renamed or transferred repository) is a failure."""
    if resp.status_code == 422:
        raise ValidationError(field="payload", reason=f"{what}: {extract_error_message(resp)}")
    if not 200 <= resp.status_code < 300:
        location = resp.headers.get("Location")
        moved = f" (moved to {location})" if location and 300 <= resp.status_code < 400 else ""
        raise AdapterError(
            backend=GITHUB_SPEC.name, message=f"{what} failed: {resp.status_code}{moved}"
        )


_PARENT_URL = re.compile(r"/repos/([^/]+/[^/]+)/issues/(\d+)$")
_CLOSING_REF = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+((?:[\w.-]+/[\w.-]+)?)#(\d+)", re.IGNORECASE
)


def _issue_ref(repo_full: str, number: str) -> ItemRef:
    return ItemRef(
        external_id=f"{repo_full}#{number}",
        title=f"{repo_full}#{number}",
        url=f"https://github.com/{repo_full}/issues/{number}",
    )


def _parent_ref(parent_issue_url: object) -> ItemRef | None:
    """Parent from the API ``parent_issue_url`` (``.../repos/o/r/issues/12``)."""
    match = _PARENT_URL.search(str(parent_issue_url or ""))
    return _issue_ref(match.group(1), match.group(2)) if match else None


def _closing_refs(body: str, repo_full: str) -> set[ItemRef]:
    """References like "closes #12" or "fixes other/repo#3" in an issue body."""
    return {_issue_ref(m.group(1) or repo_full, m.group(2)) for m in _CLOSING_REF.finditer(body)}


def _repo_full_from_html_url(html_url: str) -> str | None:
    """Extract "owner/repo" from a GitHub issue/PR URL, or None if unrecognised."""
    if not html_url:
        return None
    parts = html_url.rstrip("/").split("/")
    if len(parts) < 5 or "github.com" not in parts[2]:
        return None
    return f"{parts[3]}/{parts[4]}"


def _native_mentions(text: str) -> str:
    """GitHub's own mention is plain ``@login``: each stored token becomes one."""
    return replace_mentions(text, lambda m: f"@{m.person_id}")


def _parse_owner_repo(external_url: str | None) -> tuple[str, str]:
    """Extract (owner, repo) from a GitHub issue/PR URL.

    GitHub sync stores only the issue number in `external_id` because the
    repo identity lives in `external_url`. Writes need both.
    """
    if not external_url:
        raise AdapterError(
            backend=GITHUB_SPEC.name,
            message="cannot resolve issue: external_url missing",
        )
    # Expect: https://github.com/{owner}/{repo}/issues/{n}
    parts = external_url.rstrip("/").split("/")
    if len(parts) < 7 or "github.com" not in parts[2]:
        raise AdapterError(
            backend=GITHUB_SPEC.name,
            message=f"unrecognised github URL: {external_url}",
        )
    return parts[3], parts[4]


__all__ = ["GitHubSource"]


def _comment(raw: dict[str, Any]) -> Comment:
    """One GitHub issue comment, as listed or as answered when created."""
    return Comment(
        author=str((raw.get("user") or {}).get("login") or "unknown"),
        body=str(raw.get("body") or ""),
        created_at=str(raw.get("created_at") or ""),
    )
