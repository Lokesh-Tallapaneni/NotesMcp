"""Every query key the web client writes into a URL is one the server accepts.

Since unknown query parameters are a 422 (API-002), a misspelt key is a broken page, not an
ignored filter. Keys in a string literal that also names the route are checked against that
route; keys in fragments appended elsewhere must be accepted by at least one route.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

STATIC = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static"
LITERAL = re.compile(r"\"([^\"\n]*[?&][a-z_]+=[^\"\n]*)\"|'([^'\n]*[?&][a-z_]+=[^'\n]*)'")
KEY = re.compile(r"[?&]([a-z_]+)=")
# Page URLs: their query is read by the page's own script, not by an API route
# (``?show=archived`` is the Projects page keeping its tab in its own address).
PAGES = ("/settings", "/search?", "/notes?", "/agents?", "/settings/login", "?show=")


@pytest.fixture(scope="module")
def routes() -> Iterator[dict[str, set[str]]]:
    client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    spec: dict[str, Any] = client.get("/openapi.json").json()
    out: dict[str, set[str]] = {}
    for path, ops in spec["paths"].items():
        # api.js names both prefixes' paths without the prefix; the paths do not overlap.
        prefix = next((p for p in ("/api/v1", "/api/ui") if path.startswith(p + "/")), None)
        if prefix is not None:
            names = out.setdefault(path.removeprefix(prefix), set())
            for op in ops.values():
                names |= {p["name"] for p in op.get("parameters", []) if p["in"] == "query"}
    yield out


def _literals() -> Iterator[tuple[str, str]]:
    for js in sorted(STATIC.glob("*.js")):
        for match in LITERAL.finditer(js.read_text(encoding="utf-8")):
            text = match.group(1) or match.group(2)
            # Markup links to pages (``<a href="/settings?tab=keys">``) are not API calls.
            if "<" not in text and not text.startswith(PAGES):
                yield js.name, text


def _route_for(text: str, routes: dict[str, set[str]]) -> str | None:
    path = text.split("?")[0].removeprefix("/api/v1").removeprefix("/api/ui")
    return path if path in routes else None


def test_the_scan_finds_the_client_queries() -> None:
    assert sum(1 for _ in _literals()) >= 20
    assert {route for route, _ in _object_queries()} >= {"/tree", "/tasks/view", "/map"}


# Query objects: ``uiQuery("/path", { key: ... })`` in api.js, and the page helpers that build the
# object a route's client function sends (their own literal plus what each call site adds).
UI_QUERY = re.compile(r'uiQuery\("(/[^"]+)",\s*\{([^}]*)\}')
BUILDERS = {"graph.js": ("treeQuery", "/tree"), "tasks.js": ("pageQuery", "/tasks/view")}
OBJECT_KEY = re.compile(r"(?:\{|,)\s*([a-z_]+)\s*:")


def _object_queries() -> Iterator[tuple[str, str]]:
    api = (STATIC / "api.js").read_text(encoding="utf-8")
    for route, body in UI_QUERY.findall(api):
        yield from ((route, key) for key in OBJECT_KEY.findall("{" + body))
    for name, (builder, route) in BUILDERS.items():
        js = (STATIC / name).read_text(encoding="utf-8")
        body = js.split(f"function {builder}(", 1)[1].split("\n  }", 1)[0]
        calls = re.findall(builder + r"\((\{[^}]*\})", js)
        for text in (body, *calls):
            yield from ((route, key) for key in OBJECT_KEY.findall(text))


def test_keys_in_query_objects_are_accepted_by_their_route(routes: dict[str, set[str]]) -> None:
    wrong = sorted({f"{route} ({key})" for route, key in _object_queries()
                    if key not in routes[route]})  # fmt: skip
    assert wrong == []


def test_keys_next_to_their_route_are_accepted_by_it(routes: dict[str, set[str]]) -> None:
    wrong = [
        f"{name}: {text} ({key})"
        for name, text in _literals()
        if (path := _route_for(text, routes)) is not None
        for key in KEY.findall(text)
        if key not in routes[path]
    ]
    assert wrong == [], "; ".join(wrong)


def test_every_other_key_is_accepted_somewhere(routes: dict[str, set[str]]) -> None:
    known = set().union(*routes.values())
    wrong = [
        f"{name}: {text} ({key})"
        for name, text in _literals()
        if _route_for(text, routes) is None
        for key in KEY.findall("?" + text if "=" in text and text[0] not in "?&/" else text)
        if key not in known
    ]
    assert wrong == [], "; ".join(wrong)
