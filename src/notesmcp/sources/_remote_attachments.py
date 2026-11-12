"""Files attached to a synced item, read from the payload the last sync already stored."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote, urlsplit

_UUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
MAX_ATTACHMENTS = 50


def remote_attachments(source: str, payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Name, size and a link for each file the source says is attached; unknown sources have none.

    Azure files open through the signed-in proxy (the PAT never reaches the browser). Notion's
    file properties carry their own URLs. GitHub has no attachment API and Todoist keeps files on
    comments, so neither contributes here.
    """
    if source == "azure":
        found = _azure(payload)
    elif source == "notion":
        found = _notion(payload)
    else:
        found = []
    return found[:MAX_ATTACHMENTS]


def _azure(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for relation in payload.get("relations") or []:
        if not isinstance(relation, Mapping) or relation.get("rel") != "AttachedFile":
            continue
        match = _UUID.search(urlsplit(str(relation.get("url") or "")).path)
        if match is None:
            continue
        attrs = relation.get("attributes") or {}
        name = str(attrs.get("name") or _file_name(str(relation.get("url") or "")) or "attachment")
        out.append(
            {
                "name": name,
                "size": _int(attrs.get("resourceSize")),
                "href": f"/api/v1/sources/azure/attachment/{match.group(0).lower()}",
                "from": "azure",
            }
        )
    return out


def _notion(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    props = payload.get("properties") or {}
    for prop in props.values() if isinstance(props, Mapping) else []:
        if not isinstance(prop, Mapping) or prop.get("type") != "files":
            continue
        for entry in prop.get("files") or []:
            kind = entry.get("type") if isinstance(entry, Mapping) else None
            url = (entry.get(kind) or {}).get("url") if kind in {"file", "external"} else None
            if url and str(url).startswith("https://"):
                out.append(
                    {
                        "name": str(entry.get("name") or "file"),
                        "size": None,
                        "href": str(url),
                        "from": "notion",
                    }
                )
    return out


def _file_name(url: str) -> str:
    query = urlsplit(url).query
    for part in query.split("&"):
        if part.startswith("fileName="):
            return unquote(part.split("=", 1)[1])
    return ""


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


__all__ = ["MAX_ATTACHMENTS", "remote_attachments"]
