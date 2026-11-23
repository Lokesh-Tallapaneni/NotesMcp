"""OAuth refresh-token auth for the blob stores whose access tokens are short-lived."""

from __future__ import annotations

from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta

import httpx

from notesmcp.adapters.blob._http_store import BACKEND
from notesmcp.core.errors import AdapterError, ConfigError

# Refresh this long before the provider's stated expiry so a request never carries a dead token.
EXPIRY_MARGIN = timedelta(seconds=60)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class RefreshTokenAuth(httpx.Auth):
    """Bearer auth that trades a refresh token for an access token and renews it.

    The access token is cached until shortly before it expires. A 401 triggers one exchange and one
    retry; a second 401 is returned to the caller.
    """

    requires_response_body = True

    def __init__(
        self,
        *,
        label: str,
        token_url: str,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        client_names: str,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._label = label
        self._token_url = token_url
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._client_names = client_names
        self._clock = clock or _utcnow
        self._access_token: str | None = None
        self._expires_at: datetime | None = None

    def _is_fresh(self) -> bool:
        if self._access_token is None:
            return False
        return self._expires_at is None or self._clock() < self._expires_at - EXPIRY_MARGIN

    def _token_request(self) -> httpx.Request:
        return httpx.Request(
            "POST",
            self._token_url,
            data={
                "grant_type": "refresh_token",
                "refresh_token": self._refresh_token,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
        )

    def _accept(self, resp: httpx.Response) -> None:
        try:
            body = resp.json()
        except ValueError:
            body = None
        body = body if isinstance(body, dict) else {}
        if resp.status_code != 200:
            error = str(body.get("error") or "")
            if error in ("invalid_client", "unauthorized_client"):
                raise ConfigError(f"{self._label} rejected the {self._client_names} ({error})")
            if error == "invalid_grant":
                raise ConfigError(
                    f"{self._label} refresh token is revoked or expired ({error}); "
                    "generate a new one"
                )
            raise AdapterError(
                backend=BACKEND,
                message=f"{self._label} token exchange failed: {resp.status_code} {error}".rstrip(),
            )
        token = body.get("access_token")
        if not isinstance(token, str) or not token:
            raise AdapterError(
                backend=BACKEND,
                message=f"{self._label} token exchange failed: no access_token in the answer",
            )
        expires_in = body.get("expires_in")
        self._access_token = token
        self._expires_at = (
            self._clock() + timedelta(seconds=expires_in)
            if isinstance(expires_in, int | float)
            else None
        )

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        if not self._is_fresh():
            self._accept((yield self._token_request()))
        request.headers["Authorization"] = f"Bearer {self._access_token}"
        response = yield request
        if response.status_code != 401:
            return
        self._accept((yield self._token_request()))
        request.headers["Authorization"] = f"Bearer {self._access_token}"
        yield request


__all__ = ["EXPIRY_MARGIN", "RefreshTokenAuth"]
