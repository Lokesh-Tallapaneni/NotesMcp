"""Helpers for tests that check what a route's published schema promises."""

from __future__ import annotations

from typing import Any


def resolve(spec: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """Follow ``$ref`` links until the schema itself."""
    while "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].split("/")[-1]]
    return schema


def response_schema(spec: dict[str, Any], path: str, method: str) -> dict[str, Any]:
    """The JSON schema a route promises for its success answer (resolved), or an empty dict.

    A delete answers 204 with no body, so its schema is empty.
    """
    responses = spec["paths"][path][method]["responses"]
    success = next((responses[code] for code in ("200", "201", "204") if code in responses), {})
    content = success.get("content", {}).get("application/json", {})
    return resolve(spec, content.get("schema", {}))


def fields(spec: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """Named fields of an object schema (empty when it names none)."""
    props: dict[str, Any] = resolve(spec, schema).get("properties", {})
    return props


def map_value(spec: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """The value schema of a map keyed by id, resolved (empty when it is not a typed map)."""
    extra = resolve(spec, schema).get("additionalProperties")
    return resolve(spec, extra) if isinstance(extra, dict) else {}


def list_item(spec: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """The item schema of a list, resolved."""
    return resolve(spec, resolve(spec, schema).get("items", {}))
