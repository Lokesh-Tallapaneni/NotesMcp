"""GitHubSource — multi-repo SourceProvider that writes issues into UnifiedCache.

Fetches paginated issues for each configured repository over its own `httpx` client and maps
each issue → `UnifiedCache.upsert_item`, writing straight to the unified `items` table rather
than the per-backend `gh_items` row shape.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar

import httpx

from notesmcp.adapters._http_errors import extract_error_message
from notesmcp.adapters.github.client import github_auth_headers, parse_github_rate_limit
from notesmcp.aggregator.provider import (
    Comment,
    HealthCheck,
    RemoteHit,
    SourceStatus,
    SyncResult,
    WebhookResult,
)
from notesmcp.cache.unified import NO_LIMIT, UnifiedCache
from notesmcp.core.clock import Clock, utc_now
from notesmcp.core.errors import AdapterError, NotFoundError, ValidationError
from notesmcp.core.models import LinkType, SourceName
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.sources._budget import Checkpoint, SyncBudget
from notesmcp.sources._helpers import (
    is_assigned_to_me,
    remove_reported_deleted,
    resolve_or_mint,
    sync_tags,
)
from notesmcp.sources._project_cache import _ProjectIdCache
from notesmcp.sources._relations import ItemRef, RelationRefs, apply_relations
from notesmcp.sources._sync_runner import track_sync
from notesmcp.sources._time import ms_since, parse_iso
from notesmcp.sources.base import BaseSource

if TYPE_CHECKING:
    from notesmcp.config import Settings

# Issue webhook actions after which the issue no longer exists under its old number.
_GONE_ACTIONS = frozenset({"deleted", "transferred"})

logger = logging.getLogger(__name__)

_REPO_FULL = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")

_BASE_URL = "https://api.github.com"


class GitHubSource(BaseSource):
    name = SourceName.GITHUB.value
    is_remote = True
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = CredentialSchema(
        source="github",
        title="GitHub",
        fields=(
            CredentialField(
                key="token",
                env_var="NOTESMCP_GITHUB_TOKEN",
                label="Personal Access Token",
                kind="secret",
                required=True,
                help_text="A classic or fine-grained PAT with read access to issues and PRs.",
            ),
            CredentialField(
                key="login",
                env_var="NOTESMCP_GITHUB_LOGIN",
                label="GitHub username",
                kind="text",
                required=True,
            ),
            CredentialField(
                key="owners",
                env_var="NOTESMCP_GITHUB_OWNERS",
                label="Owners/orgs (comma list)",
                kind="list",
                required=True,
                help_text="Comma-separated list of users/orgs to scan for assigned issues.",
            ),
            # Webhook field is opt-in. Operators register a webhook in GitHub's
            # repo settings pointed at /webhooks/github with this shared secret;
            # incoming deliveries get HMAC-SHA256 verified against it.
            CredentialField(
                key="webhook_secret",
                env_var="NOTESMCP_GITHUB_WEBHOOK_SECRET",
                label="Webhook secret",
                kind="secret",
                required=False,
                help_text=(
                    "Optional. Configure the same value in GitHub's webhook UI "
                    "to enable push notifications for assigned-to-me deltas."
                ),
            ),
        ),
    )

    def __init__(self, *, cache: UnifiedCache, settings: Settings, clock: Clock = utc_now) -> None:
        self._cache = cache
        self._settings = settings
        self._clock = clock
        self._token = settings.github_token or ""
        self._login = settings.github_login or ""
        self._owners_raw = settings.github_owners or ""
        self._timeout = httpx.Timeout(10.0, read=settings.github_request_timeout)
        self._last_sync_at: datetime | None = None
        self._last_error: str | None = None
        self._ratelimit_remaining: int | None = None
        self._ratelimit_resets_at: datetime | None = None
        self._projects = _ProjectIdCache(cache=cache, source="github")
        self._owner_kinds: dict[str, str] = {}
        self._synced_repos: list[str] = []
        self._failed_repos: dict[str, str] = {}

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> GitHubSource:
        cls.CREDENTIAL_SCHEMA.validate_required(creds)
        from notesmcp.config import Settings

        settings = Settings()
        settings.github_token = creds["token"]
        settings.github_login = creds["login"]
        settings.github_owners = creds["owners"]
        return cls(cache=cache, settings=settings)

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        """Sync every configured repository; one failing owner or repo does not stop the rest.

        Failures are named in ``last_error`` and make the run ``partial``. Only a complete run
        with no failures purges items of repositories that are no longer configured.
        """
        budget = SyncBudget.from_settings(self._settings)
        synced: list[str] = []
        failed: dict[str, str] = {}
        cut_by_budget = False
        async with track_sync(self.name, logger) as state, self._http() as http:
            for owner_or_repo in self._parse_owners():
                if cut_by_budget:
                    break
                try:
                    repos = await self._resolve_repos(http, owner_or_repo)
                except (AdapterError, httpx.HTTPError) as e:
                    if self._rate_limit_exhausted():
                        raise
                    failed[owner_or_repo] = _describe(e)
                    continue
                for repo_full in repos:
                    # Always finish one page of work per run, so a tiny budget still progresses.
                    if budget.exhausted and budget.items > 0:
                        cut_by_budget = True  # untouched repos wait for the next run
                        break
                    try:
                        count, more = await self._sync_repo(
                            http, repo_full, identity, since, budget
                        )
                    except (AdapterError, httpx.HTTPError) as e:
                        if self._rate_limit_exhausted():
                            raise
                        failed[repo_full] = _describe(e)
                        continue
                    synced.append(repo_full)
                    state.upserted += count
                    cut_by_budget = cut_by_budget or more
            if failed and not synced and not cut_by_budget:
                raise AdapterError(backend="github", message=_failure_summary(failed))
            state.partial = cut_by_budget or bool(failed)
            if not state.partial:
                state.deleted += await self._remove_unconfigured_items()
        self._synced_repos = synced
        self._failed_repos = failed
        logger.info(
            "github_repos_synced",
            extra={"source": self.name, "repos": synced, "failed": sorted(failed)},
        )
        if state.result.outcome == "ok" or (failed and not cut_by_budget):
            self._last_sync_at = self._clock()
        self._last_error = state.last_error or (_failure_summary(failed) if failed else None)
        return state.result

    async def sync_status(self) -> SourceStatus:
        items_cached = await self._cache.count_items(source="github")
        return SourceStatus(
            name=self.name,
            last_sync_at=self._last_sync_at,
            items_cached=items_cached,
            ratelimit_remaining=self._ratelimit_remaining,
            ratelimit_resets_at=self._ratelimit_resets_at,
            last_error=self._last_error,
            next_retry_after=None,
        )

    @property
    def identity(self) -> str:
        return self._login

    async def backend_info(self) -> dict[str, object]:
        return {
            "backend": "github",
            "identity": {"login": self._login},
            "is_remote": True,
            "repos_synced": list(self._synced_repos),
            "repos_failed": dict(self._failed_repos),
        }

    async def health_check(self) -> HealthCheck:
        """Check the token, then that every configured owner or repository is visible to it."""
        t0 = datetime.now(UTC)
        try:
            async with self._http() as http:
                resp = await http.get("/user")
                if resp.status_code >= 400:
                    return HealthCheck(
                        healthy=False,
                        latency_ms=ms_since(t0),
                        exc_class=f"HTTP{resp.status_code}",
                    )
                for entry in self._parse_owners():
                    path = f"/repos/{entry}" if "/" in entry else f"/users/{entry}"
                    resp = await http.get(path)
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
        except httpx.HTTPError as e:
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
        if secret:
            signature = lookup.get("x-hub-signature-256", "")
            digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
            expected = f"sha256={digest}"
            # Bytes, not str: compare_digest raises TypeError on a non-ASCII str.
            if not hmac.compare_digest(signature.encode("utf-8"), expected.encode("ascii")):
                return WebhookResult(
                    accepted=False,
                    triggered_sync=False,
                    changed_item_ids=[],
                    detail="signature verification failed",
                )
        else:
            logger.warning(
                "github_webhook_unsigned",
                extra={
                    "tool": "github_webhook",
                    "hint": (
                        "configure NOTESMCP_GITHUB_WEBHOOK_SECRET to verify webhook signatures"
                    ),
                },
            )

        event = lookup.get("x-github-event", "")
        if event not in {"issues", "pull_request"}:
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
        issue_obj = payload.get("issue") or payload.get("pull_request") or {}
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
        # Only a signed delivery may delete: an unsigned one could be anyone's.
        if secret and event == "issues" and action in _GONE_ACTIONS:
            await remove_reported_deleted(self._cache, source="github", external_ids=[external_id])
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
        await self._patch_issue(external_id, external_url, {"body": body})

    async def set_due(
        self, *, external_id: str, external_url: str | None, due_at: datetime | None
    ) -> None:
        # GitHub issues don't carry due dates — out of scope for write-through.
        raise NotImplementedError

    async def add_comment(self, *, external_id: str, external_url: str | None, body: str) -> None:
        """Append a comment to the GitHub issue."""
        if not body or not body.strip():
            raise ValidationError(field="body", reason="comment body must not be empty")
        owner, repo = _parse_owner_repo(external_url)
        number = external_id.rsplit("#", 1)[1] if "#" in external_id else external_id
        await self._post(f"/repos/{owner}/{repo}/issues/{number}/comments", {"body": body})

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
        async with self._http() as http:
            try:
                resp = await http.patch(f"/repos/{owner}/{repo}/issues/{number}", json=payload)
            except httpx.HTTPError as e:
                raise AdapterError(
                    backend="github",
                    message=f"cannot reach GitHub: {type(e).__name__}",
                ) from e
            self._record_rate_limit(resp)
            _require_2xx(resp, "github issue patch")

    async def _post(self, path: str, payload: dict[str, Any]) -> None:
        async with self._http() as http:
            try:
                resp = await http.post(path, json=payload)
            except httpx.HTTPError as e:
                raise AdapterError(
                    backend="github",
                    message=f"cannot reach GitHub: {type(e).__name__}",
                ) from e
            self._record_rate_limit(resp)
            _require_2xx(resp, f"github POST {path}")

    async def _delete(self, path: str, *, allow_404: bool = False) -> None:
        async with self._http() as http:
            try:
                resp = await http.delete(path)
            except httpx.HTTPError as e:
                raise AdapterError(
                    backend="github",
                    message=f"cannot reach GitHub: {type(e).__name__}",
                ) from e
            self._record_rate_limit(resp)
            if resp.status_code == 404 and allow_404:
                return
            _require_2xx(resp, f"github DELETE {path}")

    # Internal helpers ---------------------------------------------------

    def _repo_is_configured(self, repo_full: str) -> bool:
        """Whether ``owner/repo`` sits under a configured owner or is a configured repository."""
        owner = repo_full.split("/", 1)[0].lower()
        wanted = repo_full.lower()
        return any(entry.lower() in {owner, wanted} for entry in self._parse_owners())

    def _parse_owners(self) -> list[str]:
        return [o.strip() for o in self._owners_raw.split(",") if o.strip()]

    @asynccontextmanager
    async def _http(self) -> AsyncIterator[httpx.AsyncClient]:
        # Not the per-backend _GitHubClient: it is single-(owner, repo) and probes auth on open(),
        # neither of which fits multi-repo aggregation. Headers and rate-limit parsing are shared.
        # Built in a thread: TLS setup is CPU-bound and would hold the event loop.
        client = await asyncio.to_thread(
            httpx.AsyncClient,
            base_url=_BASE_URL,
            headers=github_auth_headers(self._token),
            timeout=self._timeout,
        )
        async with client as http:
            yield http

    async def _get(
        self,
        http: httpx.AsyncClient,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        if self._rate_limit_exhausted():
            raise AdapterError(
                backend="github",
                message=f"rate limit exhausted until {self._ratelimit_resets_at}",
            )
        resp = await http.get(path, params=params)
        self._record_rate_limit(resp)
        return resp

    async def _iter_pages(
        self,
        http: httpx.AsyncClient,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> AsyncIterator[list[Any]]:
        """Yield one page at a time, following ``Link: rel="next"`` (nothing is accumulated)."""
        next_url: str | None = path
        next_params: dict[str, Any] | None = params
        while next_url is not None:
            resp = await self._get(http, next_url, params=next_params)
            if resp.status_code != 200:
                raise AdapterError(
                    backend="github",
                    message=f"unexpected status {resp.status_code} for {next_url}",
                )
            body = resp.json()
            if not isinstance(body, list):
                raise AdapterError(
                    backend="github",
                    message=f"expected list response from {next_url}",
                )
            yield body
            next_url = _parse_next_link(resp.headers.get("Link"))
            next_params = None  # follow-up URL already carries query

    async def _get_all(
        self,
        http: httpx.AsyncClient,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> list[Any]:
        """Every page of a list endpoint (GitHub paginates at 30 by default, 100 at most)."""
        results: list[Any] = []
        async for page in self._iter_pages(http, path, params=params):
            results.extend(page)
        return results

    async def _resolve_repos(self, http: httpx.AsyncClient, owner_or_repo: str) -> list[str]:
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
        elif await self._owner_kind(http, owner_or_repo) == "org":
            path = f"/orgs/{owner_or_repo}/repos"
            params["type"] = "all"
        else:
            path = f"/users/{owner_or_repo}/repos"
        body = await self._get_all(http, path, params=params)
        return [str(r["full_name"]) for r in body if isinstance(r, dict) and r.get("full_name")]

    async def _owner_kind(self, http: httpx.AsyncClient, owner: str) -> str:
        """``org`` or ``user`` for an owner name, looked up once per process."""
        kind = self._owner_kinds.get(owner)
        if kind is None:
            resp = await self._get(http, f"/users/{owner}")
            if resp.status_code == 404:
                raise AdapterError(
                    backend="github",
                    message=f"owner {owner} not found or not visible to this token",
                )
            if resp.status_code != 200:
                raise AdapterError(
                    backend="github", message=f"owner lookup failed for {owner}: {resp.status_code}"
                )
            kind = "org" if resp.json().get("type") == "Organization" else "user"
            self._owner_kinds[owner] = kind
        return kind

    async def _remove_unconfigured_items(self) -> int:
        """Drop cached issues of repositories no longer under a configured owner or repository."""
        rows = await self._cache.find_item_rows(
            source="github", include_archived=True, include_snoozed=True, limit=NO_LIMIT
        )
        stale = {
            str(r["external_id"])
            for r in rows
            if r.get("external_id")
            and "#" in str(r["external_id"])
            and not self._repo_is_configured(str(r["external_id"]).rsplit("#", 1)[0])
        }
        return await remove_reported_deleted(self._cache, source="github", external_ids=stale)

    async def _sync_repo(
        self,
        http: httpx.AsyncClient,
        repo_full: str,
        identity: str | None,
        since: datetime | None,
        budget: SyncBudget,
    ) -> tuple[int, bool]:
        """Stream one repo's issues oldest-change-first, checkpointing after every page.

        Returns ``(items upserted, stopped early with more to fetch)``. The next run resumes from
        the checkpoint, so nothing is re-fetched and memory holds a single page.
        """
        owner, repo = repo_full.split("/", 1)
        checkpoint = Checkpoint(self._cache, f"github:{repo_full}")
        params: dict[str, Any] = {
            "state": "all",
            "per_page": 100,
            "sort": "updated",
            "direction": "asc",
        }
        resume_from = since.isoformat() if since is not None else await checkpoint.get()
        if resume_from is not None:
            params["since"] = resume_from
        count = 0
        async for page in self._iter_pages(http, f"/repos/{owner}/{repo}/issues", params=params):
            for issue in page:
                # /issues includes PRs; skip them so we don't pollute the cache.
                if issue.get("pull_request") is not None:
                    continue
                await self._upsert_issue(issue, identity, repo_full=repo_full, http=http)
                count += 1
            if page and since is None:
                await checkpoint.advance(str(page[-1]["updated_at"]))
            budget.spend(len(page))
            if budget.exhausted:
                return count, True
        return count, False

    async def _upsert_issue(
        self,
        issue: dict[str, Any],
        identity: str | None,
        *,
        repo_full: str | None = None,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        # Composite key keeps multi-repo issue numbers from colliding on the
        # cache's UNIQUE(source, external_id) constraint.
        repo_full = repo_full or _repo_full_from_html_url(str(issue.get("html_url") or ""))
        if not repo_full:
            raise AdapterError(
                backend="github",
                message="cannot derive owner/repo for issue upsert",
            )
        external_id = f"{repo_full}#{issue['number']}"
        item_id = await resolve_or_mint(self._cache, source="github", external_id=external_id)
        assignees = issue.get("assignees") or []
        assigned = is_assigned_to_me(identity, [a.get("login") for a in assignees])
        project_id = await self._projects.ensure(external_id=repo_full, display_name=repo_full)
        meta = _extract_issue_metadata(issue)
        done = issue.get("state") == "closed"
        await self._cache.upsert_item(
            id=item_id,
            source="github",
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
        await self._sync_issue_labels(item_id, issue.get("labels") or [])
        await apply_relations(
            self._cache,
            source="github",
            item_id=item_id,
            refs=await self._issue_relations(issue, repo_full, http),
        )

    async def _done_at(self, issue: dict[str, Any], external_id: str) -> datetime | None:
        """GitHub's ``closed_at``; without one, the completion time already stored is kept."""
        closed_at = parse_iso(issue.get("closed_at"))
        if closed_at is not None:
            return closed_at
        row = await self._cache.get_item_by_external(source="github", external_id=external_id)
        return parse_iso(row.get("done_at")) if row else None

    async def list_comments(
        self, *, external_id: str, external_url: str | None, limit: int
    ) -> list[Comment]:
        """Issue comments, oldest first (``GET /repos/{o}/{r}/issues/{n}/comments``)."""
        owner, repo = _parse_owner_repo(external_url)
        number = external_id.rsplit("#", 1)[1] if "#" in external_id else external_id
        async with self._http() as http:
            resp = await self._get(
                http,
                f"/repos/{owner}/{repo}/issues/{number}/comments",
                params={"per_page": min(limit, 100)},
            )
        if resp.status_code == 404:
            raise NotFoundError(f"github issue not found: {owner}/{repo}#{number}")
        if resp.status_code != 200:
            raise AdapterError(backend="github", message=f"comments failed: {resp.status_code}")
        return [
            Comment(
                author=str((c.get("user") or {}).get("login") or "unknown"),
                body=str(c.get("body") or ""),
                created_at=str(c.get("created_at") or ""),
            )
            for c in resp.json()[:limit]
        ]

    async def search_remote(self, text: str, limit: int) -> list[RemoteHit]:
        """Live issue search (``GET /search/issues``, 30 requests/min) for the configured owners.

        ``org:`` or ``user:`` qualifies a bare owner (looked up once), ``repo:`` a full name.
        """
        qualifiers = []
        async with self._http() as http:
            for owner in self._parse_owners():
                if "/" in owner:
                    qualifiers.append(f"repo:{owner}")
                    continue
                qualifiers.append(f"{await self._owner_kind(http, owner)}:{owner}")
            query = f"{text} is:issue {' '.join(qualifiers)}".strip()
            resp = await self._get(http, "/search/issues", params={"q": query, "per_page": limit})
            if resp.status_code != 200:
                raise AdapterError(
                    backend="github", message=f"issue search failed: {resp.status_code}"
                )
            hits = []
            for item in resp.json().get("items", []):
                repo_full = str(item.get("repository_url", "")).split("/repos/", 1)[-1]
                hits.append(
                    RemoteHit(
                        source="github",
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
        async with self._http() as http:
            resp = await self._get(http, f"/repos/{repo_full}/issues/{number}")
            if resp.status_code == 404:
                raise NotFoundError(f"github issue not found: {external_id}")
            if resp.status_code != 200:
                raise AdapterError(backend="github", message=f"fetch failed: {resp.status_code}")
            await self._upsert_issue(
                resp.json(), self._login or None, repo_full=repo_full, http=http
            )
        row = await self._cache.get_item_by_external(source="github", external_id=external_id)
        assert row is not None
        return str(row["id"])

    async def _issue_relations(
        self, issue: dict[str, Any], repo_full: str, http: httpx.AsyncClient | None
    ) -> RelationRefs:
        """Sub-issue parent, issue dependencies and "closes #N" references for one issue.

        Dependency lists cost one request each, so they are only fetched when the issue's
        ``issue_dependencies_summary`` reports a non-zero count. Without an HTTP client
        (webhook path) dependencies are left as stored.
        """
        owner, repo = repo_full.split("/", 1)
        number = issue["number"]
        base = f"/repos/{owner}/{repo}/issues/{number}/dependencies"
        summary = issue.get("issue_dependencies_summary")
        summary = summary if isinstance(summary, dict) else {}
        blocked_by: frozenset[ItemRef] | None = None
        blocks: frozenset[ItemRef] | None = None
        if http is not None:
            blocked_by = (
                await self._dependency_refs(http, f"{base}/blocked_by")
                if summary.get("blocked_by")
                else frozenset()
            )
            blocks = (
                await self._dependency_refs(http, f"{base}/blocking")
                if summary.get("blocking")
                else frozenset()
            )
        links = frozenset(
            (ref, LinkType.IMPLEMENTS)
            for ref in _closing_refs(str(issue.get("body") or ""), repo_full)
        )
        return RelationRefs(
            parent=_parent_ref(issue.get("parent_issue_url")),
            blocked_by=blocked_by,
            blocks=blocks,
            links=links,
        )

    async def _dependency_refs(self, http: httpx.AsyncClient, path: str) -> frozenset[ItemRef]:
        refs: set[ItemRef] = set()
        for other in await self._get_all(http, path, params={"per_page": 100}):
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
        await sync_tags(self._cache, item_id, names)

    def _rate_limit_exhausted(self) -> bool:
        """True while no requests are left and the reset time is unknown or still ahead."""
        if self._ratelimit_remaining != 0:
            return False
        reset = self._ratelimit_resets_at
        if reset is not None and self._clock() >= reset:
            self._ratelimit_remaining = None
            return False
        return True

    def _record_rate_limit(self, resp: httpx.Response) -> None:
        remaining, resets_at = parse_github_rate_limit(resp.headers)
        if remaining is not None:
            self._ratelimit_remaining = remaining
        if resets_at is not None:
            self._ratelimit_resets_at = resets_at


def _extract_issue_metadata(issue: dict[str, Any]) -> dict[str, Any]:
    """Pull display-worthy GitHub fields into a JSON-able metadata dict.

    Issues carry richer context than the unified ``items`` schema captures:
    multiple assignees, the state-reason transition, milestone, author, and
    label list. The web view surfaces these so the GitHub-source item page
    has parity with the Azure one.
    """
    meta: dict[str, Any] = {}
    state = issue.get("state")
    if isinstance(state, str) and state:
        meta["state"] = state
    state_reason = issue.get("state_reason")
    if isinstance(state_reason, str) and state_reason:
        meta["reason"] = state_reason
    assignees = issue.get("assignees") or []
    if isinstance(assignees, list):
        logins = [a.get("login") for a in assignees if isinstance(a, dict) and a.get("login")]
        if logins:
            primary = logins[0]
            meta["assignee"] = {"displayName": primary, "uniqueName": primary}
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
    if issue.get("pull_request") is not None:
        meta["work_item_type"] = "Pull Request"
    else:
        meta["work_item_type"] = "Issue"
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
        raise AdapterError(backend="github", message=f"{what} failed: {resp.status_code}{moved}")


def _parse_next_link(header: str | None) -> str | None:
    """Extract the rel="next" URL from a GitHub Link header, or None."""
    if not header:
        return None
    for part in header.split(","):
        segs = part.strip().split(";")
        if len(segs) < 2:
            continue
        url_seg = segs[0].strip()
        if not (url_seg.startswith("<") and url_seg.endswith(">")):
            continue
        url = url_seg[1:-1]
        for attr in segs[1:]:
            if attr.strip() == 'rel="next"':
                return url
    return None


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


def _parse_owner_repo(external_url: str | None) -> tuple[str, str]:
    """Extract (owner, repo) from a GitHub issue/PR URL.

    GitHub sync stores only the issue number in `external_id` because the
    repo identity lives in `external_url`. Writes need both.
    """
    if not external_url:
        raise AdapterError(
            backend="github",
            message="cannot resolve issue: external_url missing",
        )
    # Expect: https://github.com/{owner}/{repo}/issues/{n}
    parts = external_url.rstrip("/").split("/")
    if len(parts) < 7 or "github.com" not in parts[2]:
        raise AdapterError(
            backend="github",
            message=f"unrecognised github URL: {external_url}",
        )
    return parts[3], parts[4]


__all__ = ["GitHubSource"]
