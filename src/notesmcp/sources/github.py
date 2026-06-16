"""GitHubSource — multi-repo SourceProvider that writes issues into UnifiedCache.

Reuses the existing single-repo `_GitHubClient` per repository for paginated
issue fetches, then maps each issue → `UnifiedCache.upsert_item`. The mapping
intentionally bypasses the existing per-backend cache row shape because that
shape was modelled for the legacy `gh_items` schema; here we write straight to
the unified `items` table.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar

import httpx

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult, WebhookResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.core.ids import new_item_id
from notesmcp.credentials.errors import CredentialValidationError
from notesmcp.credentials.schema import CredentialField, CredentialSchema

if TYPE_CHECKING:
    from notesmcp.config import Settings

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.github.com"
_API_VERSION = "2022-11-28"


class GitHubSource:
    name = "github"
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

    def __init__(self, *, cache: UnifiedCache, settings: Settings) -> None:
        self._cache = cache
        self._settings = settings
        self._token = settings.github_token or ""
        self._owners_raw = settings.github_owners or ""
        self._timeout = httpx.Timeout(10.0, read=settings.github_request_timeout)
        self._last_sync_at: datetime | None = None
        self._last_error: str | None = None
        self._ratelimit_remaining: int | None = None
        self._ratelimit_resets_at: datetime | None = None

    @classmethod
    async def from_credentials(
        cls, *, cache: UnifiedCache, creds: dict[str, str | None]
    ) -> GitHubSource:
        for f in cls.CREDENTIAL_SCHEMA.required_fields():
            if not creds.get(f.key):
                raise CredentialValidationError(
                    f"missing required credential: {f.key}",
                    source="github",
                    field=f.key,
                )
        from notesmcp.config import Settings

        settings = Settings()
        settings.github_token = creds["token"]
        settings.github_login = creds["login"]
        settings.github_owners = creds["owners"]
        return cls(cache=cache, settings=settings)

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        t0 = datetime.now(UTC)
        upserted = 0
        try:
            async with self._http() as http:
                for owner_or_repo in self._parse_owners():
                    repos = await self._resolve_repos(http, owner_or_repo)
                    for repo_full in repos:
                        upserted += await self._sync_repo(http, repo_full, identity, since)
        except (AdapterError, ConfigError, httpx.HTTPError) as e:
            self._last_error = f"{type(e).__name__}: {e}"
            duration_ms = int((datetime.now(UTC) - t0).total_seconds() * 1000)
            logger.exception("github sync failed")
            return SyncResult(
                items_upserted=upserted,
                items_deleted=0,
                duration_ms=duration_ms,
                outcome="failed",
                error=self._last_error,
            )
        self._last_sync_at = datetime.now(UTC)
        self._last_error = None
        duration_ms = int((self._last_sync_at - t0).total_seconds() * 1000)
        return SyncResult(
            items_upserted=upserted,
            items_deleted=0,
            duration_ms=duration_ms,
            outcome="ok",
        )

    async def sync_status(self) -> SourceStatus:
        rows = await self._cache.find_items_raw(source="github")
        return SourceStatus(
            name=self.name,
            last_sync_at=self._last_sync_at,
            items_cached=len(rows),
            ratelimit_remaining=self._ratelimit_remaining,
            ratelimit_resets_at=self._ratelimit_resets_at,
            last_error=self._last_error,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {
            "backend": "github",
            "identity": {"login": self._settings.github_login or ""},
            "is_remote": True,
        }

    async def health_check(self) -> HealthCheck:
        t0 = datetime.now(UTC)
        try:
            async with self._http() as http:
                resp = await http.get("/user")
                if resp.status_code >= 400:
                    return HealthCheck(
                        healthy=False,
                        latency_ms=_ms_since(t0),
                        exc_class=f"HTTP{resp.status_code}",
                    )
        except httpx.HTTPError as e:
            return HealthCheck(
                healthy=False,
                latency_ms=_ms_since(t0),
                exc_class=type(e).__name__,
            )
        return HealthCheck(healthy=True, latency_ms=_ms_since(t0), exc_class=None)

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
            if not hmac.compare_digest(signature, expected):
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
            if resp.status_code >= 400:
                raise AdapterError(
                    backend="github",
                    message=f"github issue patch failed: {resp.status_code}",
                )

    # Internal helpers ---------------------------------------------------

    def _parse_owners(self) -> list[str]:
        return [o.strip() for o in self._owners_raw.split(",") if o.strip()]

    def _http(self) -> httpx.AsyncClient:
        # Bypass the legacy _GitHubClient: it is single-(owner, repo) and does an
        # auth-probe on open(), neither of which fits multi-repo aggregation. The
        # token/User-Agent/Accept headers and rate-limit parsing must stay in sync
        # with adapters/github/client.py — see CLAUDE.md "API reuse" principle.
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": _API_VERSION,
            "User-Agent": "notesmcp/0.x",
        }
        return httpx.AsyncClient(base_url=_BASE_URL, headers=headers, timeout=self._timeout)

    async def _get(
        self,
        http: httpx.AsyncClient,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        if self._ratelimit_remaining == 0:
            raise AdapterError(
                backend="github",
                message="rate limit exhausted; refusing further requests",
            )
        resp = await http.get(path, params=params)
        self._record_rate_limit(resp)
        return resp

    async def _resolve_repos(self, http: httpx.AsyncClient, owner_or_repo: str) -> list[str]:
        if "/" in owner_or_repo:
            return [owner_or_repo]
        resp = await self._get(http, f"/users/{owner_or_repo}/repos", params={"per_page": 100})
        if resp.status_code != 200:
            raise AdapterError(
                backend="github",
                message=f"list user repos failed: {resp.status_code}",
            )
        body = resp.json()
        if not isinstance(body, list):
            raise AdapterError(backend="github", message="expected list from /users/{owner}/repos")
        return [str(r["full_name"]) for r in body if r.get("full_name")]

    async def _sync_repo(
        self,
        http: httpx.AsyncClient,
        repo_full: str,
        identity: str | None,
        since: datetime | None,
    ) -> int:
        owner, repo = repo_full.split("/", 1)
        params: dict[str, Any] = {"state": "all", "per_page": 100}
        if since is not None:
            params["since"] = since.isoformat()
        resp = await self._get(http, f"/repos/{owner}/{repo}/issues", params=params)
        if resp.status_code != 200:
            raise AdapterError(
                backend="github",
                message=f"list issues failed for {repo_full}: {resp.status_code}",
            )
        issues = resp.json()
        if not isinstance(issues, list):
            raise AdapterError(backend="github", message=f"expected list from {repo_full}/issues")
        count = 0
        for issue in issues:
            # /issues includes PRs; skip them so we don't pollute the cache.
            if issue.get("pull_request") is not None:
                continue
            await self._upsert_issue(issue, identity, repo_full=repo_full)
            count += 1
        return count

    async def _upsert_issue(
        self, issue: dict[str, Any], identity: str | None, *, repo_full: str | None = None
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
        existing = await self._find_existing_id(external_id)
        item_id = existing or str(new_item_id())
        assignees = issue.get("assignees") or []
        assigned = bool(identity and identity in {a.get("login") for a in assignees})
        await self._cache.upsert_item(
            id=item_id,
            source="github",
            external_id=external_id,
            external_url=str(issue["html_url"]),
            title=str(issue["title"]),
            body=str(issue.get("body") or ""),
            is_task=True,
            done=issue.get("state") == "closed",
            assigned_to_me=assigned,
            created_at=_parse_iso(str(issue["created_at"])),
            updated_at=_parse_iso(str(issue["updated_at"])),
        )

    async def _find_existing_id(self, external_id: str) -> str | None:
        rows = await self._cache.find_items_raw(source="github")
        for row in rows:
            if row["external_id"] == external_id:
                return str(row["id"])
        return None

    def _record_rate_limit(self, resp: httpx.Response) -> None:
        if "X-RateLimit-Remaining" in resp.headers:
            with contextlib.suppress(ValueError):
                self._ratelimit_remaining = int(resp.headers["X-RateLimit-Remaining"])
        if "X-RateLimit-Reset" in resp.headers:
            with contextlib.suppress(ValueError):
                ts = int(resp.headers["X-RateLimit-Reset"])
                self._ratelimit_resets_at = datetime.fromtimestamp(ts, tz=UTC)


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


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _ms_since(t0: datetime) -> int:
    return int((datetime.now(UTC) - t0).total_seconds() * 1000)


__all__ = ["GitHubSource"]
