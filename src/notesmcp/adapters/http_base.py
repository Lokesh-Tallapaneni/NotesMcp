"""Shared async HTTP client base for REST-style adapter backends."""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
import math
import ssl
from collections.abc import Collection, Mapping
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, ClassVar

import httpx

from notesmcp.adapters.http_errors import extract_error_message
from notesmcp.core.clock import Clock, utc_now
from notesmcp.core.errors import AdapterError, NotFoundError, ValidationError

logger = logging.getLogger(__name__)

_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD"})
# A Retry-After beyond this is not waited for: a hostile or long header must not stall a sync.
MAX_RETRY_WAIT_SECONDS = 30.0
_DEFAULT_RETRY_WAIT_SECONDS = 1.0
# How long a rate-limit refusal without Retry-After pauses requests.
_REFUSAL_PAUSE_SECONDS = 60.0


async def _retry_sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


class RateLimitedError(AdapterError):
    """The backend's rate limit is spent (a 429, or no requests left until the reset)."""


def _is_retryable_status(status: int) -> bool:
    return status == 429 or 500 <= status < 600


def retry_wait(resp: httpx.Response, now: datetime) -> float | None:
    """Seconds to wait before retrying ``resp`` (429 or 5xx), or None when not worth a retry.

    Honours ``Retry-After`` (delta-seconds or HTTP-date); one past the cap is not waited for.
    """
    if not _is_retryable_status(resp.status_code):
        return None
    raw = resp.headers.get("Retry-After")
    if raw is None:
        return _DEFAULT_RETRY_WAIT_SECONDS
    wait = _retry_after_seconds(raw.strip(), now)
    if wait is None or wait > MAX_RETRY_WAIT_SECONDS:
        return None
    return wait


def _retry_after_seconds(raw: str, now: datetime) -> float | None:
    """A Retry-After value (delta-seconds or HTTP-date) in seconds; None when unreadable."""
    try:
        seconds = float(raw)
    except ValueError:
        try:
            when = parsedate_to_datetime(raw)
        except (TypeError, ValueError, IndexError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        seconds = (when - now).total_seconds()
    return max(0.0, seconds) if math.isfinite(seconds) else None


@functools.cache
def shared_tls_context() -> ssl.SSLContext:
    """The TLS context every adapter client shares; loading its certificates takes 150-450 ms."""
    return httpx.create_ssl_context()


async def warm_tls_context() -> None:
    """Load the shared TLS context off the event loop, so no search timeout pays for it."""
    await asyncio.to_thread(shared_tls_context)


class HttpClientBase:
    """Async httpx wrapper with shared rate-limit + error translation scaffolding.

    Subclasses provide the auth headers, the probe path, the probe failure
    interpretation, and (optionally) a rate-limit-reset parser. The base owns
    the AsyncClient lifecycle, the rate-limit-zero guard, and the 429/5xx +
    transport-error translation in `_request`.
    """

    _BACKEND: ClassVar[str] = ""
    _DISPLAY_NAME: ClassVar[str] = ""
    # Whether opening runs the auth probe; a client whose source checks its token in
    # health_check instead (GitHub) opens without it.
    _PROBE_ON_OPEN: ClassVar[bool] = True

    def __init__(self, *, base_url: str, timeout: httpx.Timeout, clock: Clock = utc_now) -> None:
        self._base_url = base_url
        self._timeout = timeout
        self._clock = clock
        self._http: httpx.AsyncClient | None = None
        self._ratelimit_remaining: int | None = None
        self._ratelimit_resets_at: str | None = None
        self._ratelimit_reset_wallclock: datetime | None = None

    # Subclass hooks -----------------------------------------------------

    def _build_auth_headers(self) -> dict[str, str]:
        raise NotImplementedError

    def _probe_path(self) -> str:
        raise NotImplementedError

    def _probe_method(self) -> str:
        return "GET"

    def _probe_params(self) -> dict[str, Any] | None:
        return None

    def _probe_data(self) -> dict[str, Any] | None:
        return None

    def _parse_rate_limit_reset(self, raw: str) -> str:
        """Convert the X-RateLimit-Reset header value to an ISO timestamp string.

        Default implementation passes the value through unchanged. Subclasses
        whose backend returns a Unix epoch (e.g. GitHub) override this.
        """
        return raw

    def _reset_wallclock(self, raw: str) -> datetime | None:
        """The instant the rate-limit window resets, anchored at the moment the header arrived.

        The default reads delta-seconds (Azure DevOps, Todoist); GitHub overrides it for epochs.
        """
        try:
            return self._clock() + timedelta(seconds=int(raw))
        except (ValueError, OverflowError):
            return None

    def _interpret_probe_status(self, resp: httpx.Response) -> None:
        """Inspect a non-OK probe response and raise the appropriate error.

        Subclasses translate backend-specific probe failures (401/403/404/etc.)
        into ConfigError / AdapterError. The default raises AdapterError for any
        status >= 400; ok statuses are caller-defined and handled in `open`.
        """
        if resp.status_code >= 400:
            raise AdapterError(
                backend=self._BACKEND,
                message=f"auth probe got {resp.status_code}",
            )

    def _probe_is_ok(self, resp: httpx.Response) -> bool:
        """True if the probe response indicates a healthy connection."""
        return resp.status_code == 200

    def _warn_if_rate_limit_low(self) -> None:
        """Hook for subclasses to log a warning when rate-limit nears exhaustion."""

    # Lifecycle ----------------------------------------------------------

    async def _build_client(self) -> httpx.AsyncClient:
        # The client is built in a thread too: even with the certificates loaded it does real work.
        tls = await asyncio.to_thread(shared_tls_context)
        return await asyncio.to_thread(
            httpx.AsyncClient,
            base_url=self._base_url,
            headers=self._build_auth_headers(),
            timeout=self._timeout,
            verify=tls,
        )

    async def connect(self) -> None:
        """Build the HTTP client without the auth probe; a no-op when it is already built."""
        if self._http is None:
            self._http = await self._build_client()

    async def ensure_open(self) -> None:
        """Open once (probing auth unless the client opts out); a failed open is retried."""
        if self._http is None:
            await (self.open() if self._PROBE_ON_OPEN else self.connect())

    async def open(self) -> None:
        self._http = await self._build_client()
        try:
            try:
                resp = await self._http.request(
                    self._probe_method(),
                    self._probe_path(),
                    params=self._probe_params(),
                    data=self._probe_data(),
                )
            except httpx.HTTPError as e:
                label = self._DISPLAY_NAME or self._BACKEND
                raise AdapterError(
                    backend=self._BACKEND,
                    message=f"cannot reach {label}: {type(e).__name__}",
                ) from e
            if not self._probe_is_ok(resp):
                self._interpret_probe_status(resp)
            self._record_rate_limit(resp)
        except BaseException:
            with contextlib.suppress(Exception):
                await self._http.aclose()
            self._http = None
            raise

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    # Internals ----------------------------------------------------------

    def _require_http(self) -> httpx.AsyncClient:
        if self._http is None:
            raise AdapterError(backend=self._BACKEND, message="client not opened")
        return self._http

    def _record_rate_limit(self, resp: httpx.Response) -> None:
        rem = resp.headers.get("X-RateLimit-Remaining")
        if rem is not None:
            with contextlib.suppress(ValueError):
                self._ratelimit_remaining = int(rem)
        reset = resp.headers.get("X-RateLimit-Reset")
        if reset is not None:
            self._ratelimit_resets_at = self._parse_rate_limit_reset(reset)
            self._ratelimit_reset_wallclock = self._reset_wallclock(reset)
        self._warn_if_rate_limit_low()

    @property
    def ratelimit_remaining(self) -> int | None:
        """Requests left in the current window, as the backend last said, or None."""
        return self._ratelimit_remaining

    @property
    def ratelimit_resets_at(self) -> str | None:
        """When the window resets, in the backend's own words (an ISO time), or None."""
        return self._ratelimit_resets_at

    @property
    def ratelimit_reset_wallclock(self) -> datetime | None:
        """When the current rate-limit window resets, or None when the backend never said."""
        return self._ratelimit_reset_wallclock

    def rate_limit_exhausted(self) -> bool:
        """True while no requests are left and the reset time is unknown or still ahead."""
        return self._rate_limit_exhausted()

    @property
    def next_retry_after(self) -> datetime | None:
        """When requests may start again, while the rate limit is spent; otherwise None."""
        return self._ratelimit_reset_wallclock if self._rate_limit_exhausted() else None

    def _refuse_when_rate_limited(self) -> None:
        if self._rate_limit_exhausted():
            raise RateLimitedError(
                backend=self._BACKEND,
                message=(
                    f"{self._BACKEND} rate limit exhausted; resets at {self._ratelimit_resets_at}"
                ),
            )

    def _rate_limit_exhausted(self) -> bool:
        """True while no requests are left and the reset time is unknown or still ahead."""
        if self._ratelimit_remaining != 0:
            return False
        reset = self._ratelimit_reset_wallclock
        if reset is not None and self._clock() >= reset:
            self._ratelimit_remaining = None
            return False
        return True

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any | None = None,
        data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        content_type: str | None = None,
        idempotent: bool | None = None,
    ) -> httpx.Response:
        """Issue an HTTP request and translate retryable failures to ``AdapterError``.

        An idempotent request (GET/HEAD by default; ``idempotent=True`` marks a read sent as
        POST) that gets a 429 or 5xx is retried once, after its ``Retry-After`` (1 s without
        one); a wait above ``MAX_RETRY_WAIT_SECONDS`` is not retried.

        Status-code translation contract:
        - **5xx** → raises ``AdapterError`` (transient upstream failure).
        - **429** → raises ``RateLimitedError`` and pauses later requests until its
          ``Retry-After`` (a minute without one).
        - **4xx other than 429** → response returned unchanged; subclasses
          interpret per-endpoint semantics (404 vs 403 vs 422) since they
          carry adapter-specific meaning.
        - **2xx / 3xx** → returned as-is (``require_ok`` treats 3xx as a failed write).

        ``data`` sends a form-encoded body (``application/x-www-form-urlencoded``);
        ``json`` sends a JSON body. Pass at most one of ``json`` or ``data`` —
        passing both raises ``ValueError``; passing neither is fine (GET, no-body
        POST/PATCH, etc.). Subclasses MUST NOT re-translate 5xx/429 to avoid
        double-wrapping.
        """
        if json is not None and data is not None:
            raise ValueError("HttpClientBase._request: pass either `json` or `data`, not both")
        if params is not None and "?" in path:
            # httpx replaces a query written into the path when params are given: it would be
            # dropped without a word (Azure's api-version did exactly that to ?fields=).
            raise ValueError(
                f"HttpClientBase._request: put the query of {path!r} in params, not in the path"
            )
        await self.ensure_open()
        http = self._require_http()
        send_headers = dict(headers) if headers else {}
        if content_type is not None:
            send_headers["Content-Type"] = content_type
        may_retry = method.upper() in _IDEMPOTENT_METHODS if idempotent is None else idempotent
        while True:
            self._refuse_when_rate_limited()
            try:
                resp = await http.request(
                    method,
                    path,
                    json=json,
                    data=data,
                    params=params,
                    headers=send_headers or None,
                )
            except httpx.HTTPError as e:
                raise AdapterError(
                    backend=self._BACKEND,
                    message=f"cannot reach {self._upstream_label()}: {type(e).__name__}",
                ) from e
            self._record_rate_limit(resp)
            wait = self._retry_wait(resp) if may_retry else None
            if wait is None:
                break
            may_retry = False
            logger.info(
                "http_retry",
                extra={"backend": self._BACKEND, "status": resp.status_code, "wait_s": wait},
            )
            await _retry_sleep(wait)
        if 500 <= resp.status_code < 600:
            raise AdapterError(
                backend=self._BACKEND,
                message=f"{self._upstream_label()} upstream error: {resp.status_code}",
            )
        if self._is_rate_limit_refusal(resp):
            self._pause_until_retry_after(resp)
            raise RateLimitedError(
                backend=self._BACKEND,
                message=(
                    f"{self._BACKEND} rate limit ({resp.status_code}); "
                    f"resets at {self._ratelimit_resets_at}"
                ),
            )
        return resp

    def _is_rate_limit_refusal(self, resp: httpx.Response) -> bool:
        """True when ``resp`` refuses for the rate limit; GitHub adds its secondary-limit 403."""
        return resp.status_code == 429

    def _pause_until_retry_after(self, resp: httpx.Response) -> None:
        """Refuse further requests until the refusal's Retry-After (a minute without one).

        Not every provider sends X-RateLimit-Remaining, so a refusal itself spends the window.
        """
        raw = resp.headers.get("Retry-After")
        seconds = _retry_after_seconds(raw.strip(), self._clock()) if raw else None
        until = self._clock() + timedelta(
            seconds=_REFUSAL_PAUSE_SECONDS if seconds is None else seconds
        )
        if self._ratelimit_reset_wallclock is not None and self._ratelimit_reset_wallclock > until:
            until = self._ratelimit_reset_wallclock
        self._ratelimit_remaining = 0
        self._ratelimit_reset_wallclock = until
        self._ratelimit_resets_at = until.isoformat()

    def _retry_wait(self, resp: httpx.Response) -> float | None:
        """Seconds to wait before retrying ``resp``, or None when it is not worth a retry."""
        return retry_wait(resp, self._clock())

    async def _json(
        self,
        method: str,
        path: str,
        *,
        expect: Collection[int] = (200,),
        what: str | None = None,
        status_map: Mapping[int, Exception] | None = None,
        **request_kwargs: Any,
    ) -> Any:
        """Issue a request and return its parsed body (see ``parse_json``)."""
        resp = await self._request(method, path, **request_kwargs)
        return self.parse_json(resp, expect=expect, what=what or path, status_map=status_map)

    def parse_json(
        self,
        resp: httpx.Response,
        *,
        expect: Collection[int] = (200,),
        what: str,
        status_map: Mapping[int, Exception] | None = None,
    ) -> Any:
        """Require one of ``expect`` as the status and return the parsed body.

        ``status_map`` turns specific statuses into the caller's own exception (a 404 into
        ``NotFoundError``). Any other unexpected status, or a body that is not JSON, raises
        ``AdapterError`` naming ``what`` and the upstream message, so every client reports alike.
        """
        if status_map and resp.status_code in status_map:
            raise status_map[resp.status_code]
        if resp.status_code not in expect:
            detail = extract_error_message(resp)
            raise AdapterError(
                backend=self._BACKEND,
                message=f"unexpected status {resp.status_code} for {what}: {detail}",
            )
        try:
            return resp.json()
        except ValueError as exc:
            raise AdapterError(
                backend=self._BACKEND, message=f"{what} returned a body that is not JSON"
            ) from exc

    async def download(
        self,
        path: str,
        *,
        max_bytes: int,
        what: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[bytes, str]:
        """GET a file of at most ``max_bytes`` as ``(content, content type)``, streamed.

        A larger file is refused before more than ``max_bytes`` of it is read, so a huge or
        endless answer cannot exhaust memory. Any status outside 2xx is ``"<what> failed"``.
        """
        await self.ensure_open()
        http = self._require_http()
        self._refuse_when_rate_limited()
        too_large = AdapterError(
            backend=self._BACKEND, message=f"{what} is larger than {max_bytes} bytes"
        )
        try:
            async with http.stream("GET", path, params=params) as resp:
                self._record_rate_limit(resp)
                if not 200 <= resp.status_code < 300:
                    raise AdapterError(
                        backend=self._BACKEND, message=f"{what} failed: {resp.status_code}"
                    )
                declared = resp.headers.get("Content-Length", "")
                if declared.isdigit() and int(declared) > max_bytes:
                    raise too_large
                chunks: list[bytes] = []
                size = 0
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise too_large
                    chunks.append(chunk)
                kind = resp.headers.get("Content-Type", "application/octet-stream")
        except httpx.HTTPError as e:
            raise AdapterError(
                backend=self._BACKEND,
                message=f"cannot reach {self._upstream_label()}: {type(e).__name__}",
            ) from e
        return b"".join(chunks), kind

    def require_ok(
        self,
        resp: httpx.Response,
        what: str,
        *,
        status_map: Mapping[int, Exception] | None = None,
    ) -> None:
        """Refuse any status outside 2xx, saying what the provider meant.

        ``status_map`` turns a status into the caller's own exception, as in :meth:`parse_json`.
        Otherwise a 404 is ``NotFoundError`` and a 400 or 422 a ``ValidationError`` with the
        provider's reason: neither is an outage. Anything else is ``AdapterError`` ``"<what>
        failed: <status>"``. A 3xx counts as a failure too (the client does not follow redirects,
        so the write never landed) and names where the resource moved.
        """
        status = resp.status_code
        if 200 <= status < 300:
            return
        if status_map and status in status_map:
            raise status_map[status]
        if status == 404:
            raise NotFoundError(f"{what}: not found at {self._upstream_label()}")
        if status in (400, 422):
            raise ValidationError(field="payload", reason=f"{what}: {extract_error_message(resp)}")
        location = resp.headers.get("Location")
        moved = f" (moved to {location})" if location and 300 <= status < 400 else ""
        raise AdapterError(backend=self._BACKEND, message=f"{what} failed: {status}{moved}")

    def _upstream_label(self) -> str:
        return self._DISPLAY_NAME or self._BACKEND


__all__ = ["HttpClientBase", "RateLimitedError"]
