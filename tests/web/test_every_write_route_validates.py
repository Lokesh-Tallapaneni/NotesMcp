"""Every write route answers a wrong JSON type with a 4xx, never a 500.

Walks the live OpenAPI description, so a route added later is covered without editing this file:
for each POST, PUT and PATCH body, every text field is sent as a number (alone, the rest filled
with plausible values, and all at once). A 500 means a handler trusted the type of its input.
Every true/false field is also sent as the text "yes", which must be refused, never read as true.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
WRITES = ("post", "put", "patch")
# Routes that change the server's own keys or sign-in, or never take JSON: covered elsewhere.
SKIP = {
    "/api/v1/settings/master-key",
    "/api/v1/settings/sign-in-password",
}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    svc = asyncio.run(_build_aggregator())
    yield TestClient(create_app(service=svc))


def _schema(spec: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    ref = node.get("$ref")
    if ref:
        target: Any = spec
        for part in ref.lstrip("#/").split("/"):
            target = target[part]
        return dict(target)
    return node


def _is_text(spec: dict[str, Any], node: dict[str, Any]) -> bool:
    node = _schema(spec, node)
    if node.get("type") == "string":
        return True
    return any(_is_text(spec, n) for n in node.get("anyOf", []) + node.get("oneOf", []))


def _plausible(spec: dict[str, Any], node: dict[str, Any]) -> Any:
    node = _schema(spec, node)
    kinds = [node.get("type")] + [
        _schema(spec, n).get("type") for n in node.get("anyOf", []) + node.get("oneOf", [])
    ]
    if "string" in kinds:
        return "x"
    if "boolean" in kinds:
        return False
    if "integer" in kinds or "number" in kinds:
        return 1
    if "array" in kinds:
        return []
    if "object" in kinds:
        return {}
    return None


def _cases(spec: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    cases: list[tuple[str, str, dict[str, Any]]] = []
    for path, ops in spec["paths"].items():
        if not path.startswith("/api/v1/") or path in SKIP:
            continue
        for method, op in ops.items():
            if method not in WRITES:
                continue
            content = (op.get("requestBody") or {}).get("content", {})
            body = content.get("application/json", {}).get("schema")
            if not body:
                continue
            props = _schema(spec, body).get("properties", {})
            text = [name for name, node in props.items() if _is_text(spec, node)]
            if not text:
                continue
            url = path.replace("{", "").replace("}", "")  # every path parameter becomes its name
            base = {name: _plausible(spec, node) for name, node in props.items()}
            for name in text:
                cases.append((method, url, {**base, name: 123}))
            cases.append((method, url, dict.fromkeys(text, 123)))
    return cases


def _is_flag(spec: dict[str, Any], node: dict[str, Any]) -> bool:
    node = _schema(spec, node)
    kinds = [node.get("type")] + [
        _schema(spec, n).get("type") for n in node.get("anyOf", []) + node.get("oneOf", [])
    ]
    return "boolean" in kinds


def _flag_cases(spec: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    cases: list[tuple[str, str, dict[str, Any]]] = []
    for path, ops in spec["paths"].items():
        if not path.startswith("/api/v1/") or path in SKIP:
            continue
        for method, op in ops.items():
            content = (op.get("requestBody") or {}).get("content", {})
            body = content.get("application/json", {}).get("schema")
            if method not in WRITES or not body:
                continue
            props = _schema(spec, body).get("properties", {})
            base = {name: _plausible(spec, node) for name, node in props.items()}
            url = path.replace("{", "").replace("}", "")
            cases += [
                (method, url, {**base, name: "yes"})
                for name, node in props.items()
                if _is_flag(spec, node)
            ]
    return cases


def test_text_for_a_true_or_false_field_is_refused(client: TestClient) -> None:
    # Read loosely, "yes" was true and "off" false, so a typo could complete a task.
    spec = client.get("/openapi.json").json()
    cases = _flag_cases(spec)
    assert len(cases) > 10, "the OpenAPI walk found too few true/false body fields"
    accepted = []
    for method, url, body in cases:
        r = getattr(client, method)(url, json=body, headers=H)
        # Refused for the value (422), or before the body is read (sign-in or scope).
        if r.status_code not in (401, 403, 422):
            accepted.append(f"{method.upper()} {url} {body} -> {r.status_code}")
    assert accepted == []


def test_the_walk_finds_the_write_routes(client: TestClient) -> None:
    cases = _cases(client.get("/openapi.json").json())
    assert len({(m, u) for m, u, _ in cases}) > 25, "the OpenAPI walk found too few write routes"


def test_a_number_for_any_text_field_is_never_a_500(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    failures = []
    for method, url, body in _cases(spec):
        r = getattr(client, method)(url, json=body, headers=H)
        if r.status_code >= 500:
            failures.append(f"{method.upper()} {url} {body} -> {r.status_code} {r.text[:200]}")
    assert failures == []
