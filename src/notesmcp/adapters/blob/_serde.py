"""JSON document serialization between the blob cache and a stored blob."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from notesmcp.core.errors import AdapterError

if TYPE_CHECKING:
    from notesmcp.adapters.blob.cache import _Cache

_DOC_VERSION = 1
_BACKEND = "blob"


async def dump_document(cache: _Cache) -> bytes:
    """Serialize the whole cache to a canonical JSON byte payload."""
    doc = await cache.dump_all()
    payload = {"version": _DOC_VERSION, **doc}
    return json.dumps(payload, sort_keys=True, indent=2).encode("utf-8")


async def load_document(cache: _Cache, data: bytes) -> None:
    """Replace the cache contents from a JSON byte payload."""
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise AdapterError(
            backend=_BACKEND, message=f"corrupt blob document: {e}"
        ) from e
    if not isinstance(payload, dict):
        raise AdapterError(
            backend=_BACKEND, message="blob document is not a JSON object"
        )
    version = payload.get("version")
    if version != _DOC_VERSION:
        raise AdapterError(
            backend=_BACKEND,
            message=f"unsupported blob document version: {version!r}",
        )
    await cache.load_all({
        "items": payload.get("items", []),
        "projects": payload.get("projects", []),
        "tags": payload.get("tags", []),
        "dependencies": payload.get("dependencies", []),
    })
