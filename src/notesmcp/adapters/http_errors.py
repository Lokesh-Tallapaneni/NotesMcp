"""Reading an HTTP error body, shared by the REST-style adapter clients."""

from __future__ import annotations

from typing import Any

import httpx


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


__all__ = [
    "extract_error_message",
    "safe_json_dict",
]
