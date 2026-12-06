"""Shared HTTP error translation helpers used by REST-style adapter clients."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import httpx

from notesmcp.core.errors import (
    AdapterError,
    ConfigError,
    NotesMCPError,
    NotFoundError,
    ValidationError,
)

logger = logging.getLogger(__name__)


def safe_json_dict(resp: httpx.Response) -> dict[str, Any]:
    """Return the response body as a dict, or `{}` if parsing fails or isn't a dict."""
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def extract_error_message(resp: httpx.Response, *, max_len: int = 200) -> str:
    """Extract a human-readable error message from an HTTP error response.

    Prefers the `message` field of a JSON body; falls back to truncated raw text.
    """
    body = safe_json_dict(resp)
    if body:
        msg = body.get("message")
        if msg is not None:
            return str(msg)
    return resp.text[:max_len]


_DEFAULT_STATUS_MAP: Mapping[int, type[NotesMCPError]] = {
    400: ValidationError,
    401: ConfigError,
    403: ConfigError,
    404: NotFoundError,
    422: ValidationError,
}


def translate_http_error(
    resp: httpx.Response,
    *,
    backend: str,
    what: str,
    status_map: Mapping[int, type[NotesMCPError]] | None = None,
) -> NotesMCPError:
    """Map an HTTP error response to the right NotesMCPError subtype.

    `status_map` overrides per-status mapping for the call site; codes not present
    fall back to the default ladder (400/422→ValidationError, 401/403→ConfigError,
    404→NotFoundError) and finally to AdapterError.
    """
    msg = extract_error_message(resp)
    effective_map = {**_DEFAULT_STATUS_MAP, **(status_map or {})}
    cls = effective_map.get(resp.status_code)
    if cls is ValidationError:
        return ValidationError(field="payload", reason=msg)
    if cls is ConfigError:
        logger.warning(
            "auth_refused",
            extra={"backend": backend, "status": resp.status_code, "upstream_message": msg},
        )
        return ConfigError(f"{backend} auth failed ({resp.status_code})")
    if cls is NotFoundError:
        return NotFoundError(f"{backend}: {msg}")
    if cls is AdapterError or cls is None:
        return AdapterError(
            backend=backend,
            message=f"{what} failed: {resp.status_code} {msg}",
        )
    # Custom mapping: best-effort construction by class — fall back to AdapterError.
    return AdapterError(
        backend=backend,
        message=f"{what} failed: {resp.status_code} {msg}",
    )


__all__ = [
    "extract_error_message",
    "safe_json_dict",
    "translate_http_error",
]
