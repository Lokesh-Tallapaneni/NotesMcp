# ruff: noqa: E501  (the embedded JavaScript keeps one statement per line)
"""Both clients only call routes the server has, with a method the route answers.

The web client is run for real: every operation in ``NM.server`` (static/api.js) is called in node
with stand-in arguments and the request it builds is checked against ``/openapi.json``. The Android
paths are read from the copy of ``Endpoints.kt`` under ``android/``. A server route that is renamed
or removed, or a client that keeps calling it, fails here instead of in a browser or on a phone.
The method each Android call sends is read from its API classes (``_android_calls.py``), so a
route that moves from PATCH to PUT fails here too.
The reviewed list of every route is checked by ``test_route_snapshot.py``, which needs no node.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.core.paths import API_REVISION, API_REVISION_HEADER
from notesmcp.services._shared import PATH_SEPARATOR
from notesmcp.web.app import create_app
from tests.web._android_calls import android_calls
from tests.web.conftest import _build_aggregator

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "notesmcp" / "web" / "static"
ENDPOINTS = ROOT / "android/app/src/main/kotlin/app/notesmcp/android/data/remote/Endpoints.kt"
HARNESS = Path(__file__).with_name("ds_harness.js")
METHODS = ("get", "post", "put", "patch", "delete")

# Operations that do not go through NM.api (an upload with progress); their route is asserted elsewhere.
NOT_THROUGH_NM_API = {"attachments.upload"}

# Android paths served outside the versioned API: the health probe (its own tests) and the
# password sign-in, a sign-in page route (tests/web/test_sign_in_codes.py).
OUTSIDE_THE_API = {"healthz", "settings/login/phone"}

ENUMERATE = r"""
(async function () {
  var out = [], current = null;
  NM.api = function (path, opts) {
    var body = opts && opts.body !== undefined ? opts.body : null;
    var method = (opts && opts.method) || (body !== null ? "POST" : "GET");
    current.requests.push({ method: method, path: path.split("?")[0] });
    return Promise.resolve({});
  };
  function argsFor(fn) {
    var names = (/\(([^)]*)\)/.exec(fn.toString()) || [, ""])[1].split(",").map(function (s) { return s.trim(); }).filter(Boolean);
    return names.map(function (n) {
      if (/^ids$/.test(n)) return ["x"];
      if (/body|params|fields|definition|state|values/.test(n)) return {};
      return "x";
    });
  }
  var groups = Object.keys(NM.server).filter(function (g) { return g !== "urls"; });
  for (var g = 0; g < groups.length; g++) {
    var group = NM.server[groups[g]];
    var names = Object.keys(group);
    for (var n = 0; n < names.length; n++) {
      var fn = group[names[n]];
      if (typeof fn !== "function") continue;
      current = { id: groups[g] + "." + names[n], requests: [] };
      try { await fn.apply(null, argsFor(fn)); } catch (e) { current.error = String(e); }
      out.push(current);
    }
  }
  return out;
})()
"""

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


@pytest.fixture(scope="module")
def spec() -> Iterator[dict[str, Any]]:
    client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    out: dict[str, Any] = client.get("/openapi.json").json()
    yield out


def _matcher(template: str) -> re.Pattern[str]:
    return re.compile(
        "^"
        + re.sub(r"\{[^}]+\}", "[^/]+", re.escape(template).replace(r"\{", "{").replace(r"\}", "}"))
        + "$"
    )


def _routes(spec: dict[str, Any]) -> list[tuple[str, re.Pattern[str], set[str]]]:
    return [
        (path, _matcher(path), {m for m in item if m in METHODS})
        for path, item in spec["paths"].items()
    ]


def _web_operations() -> list[dict[str, Any]]:
    done = subprocess.run(
        ["node", str(HARNESS)],
        env={
            **os.environ,
            "DS_PATH": str(STATIC / "ds.js"),
            "DS_EXTRA": str(STATIC / "api.js"),
            "DS_EXPR": ENUMERATE,
        },
        capture_output=True,
        text=True,
        timeout=60,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    out: list[dict[str, Any]] = json.loads(done.stdout)
    return out


def test_every_web_operation_calls_a_route_with_a_method_it_answers(
    spec: dict[str, Any],
) -> None:
    routes = _routes(spec)
    operations = _web_operations()
    assert len(operations) > 90, "the enumeration found too few operations"
    problems: list[str] = []
    for op in operations:
        if not op["requests"]:
            if op["id"] not in NOT_THROUGH_NM_API:
                problems.append(f"{op['id']}: sent no request with any stand-in arguments")
            continue
        for request in op["requests"]:
            path = request["path"].removeprefix("/api/v1") or "/"
            method = request["method"].lower()
            hits = [r for r in routes if r[1].match(path) or r[1].match(request["path"])]
            if not hits:
                problems.append(
                    f"{op['id']}: {request['method']} {request['path']} is not a server route"
                )
            elif not any(method in methods for _, _, methods in hits):
                answers = sorted({m for _, _, methods in hits for m in methods})
                problems.append(
                    f"{op['id']}: {request['method']} {request['path']} (the route answers {answers})"
                )
    assert not problems, "\n".join(problems)


def _android_paths() -> dict[str, str]:
    text = ENDPOINTS.read_text(encoding="utf-8")
    constants: dict[str, str] = {}
    for name, value in re.findall(r'(?:private\s+)?const val (\w+) = "([^"]*)"', text):
        constants[name] = value

    def resolve(value: str, params: set[str]) -> str:
        def sub(match: re.Match[str]) -> str:
            name = match.group(1)
            if name in params:
                return "{p}"
            return resolve(constants[name], set())

        return re.sub(r"\$(\w+)", sub, value)

    prefixes = {"API", "UI"}
    paths = {
        name: resolve(value, set()) for name, value in constants.items() if name not in prefixes
    }
    for name, params, value in re.findall(r'fun (\w+)\(([^)]*)\) = "([^"]*)"', text):
        names = {p.split(":")[0].strip() for p in params.split(",") if p.strip()}
        paths[name + "()"] = resolve(value, names)
    return paths


def test_every_android_path_is_a_server_route(spec: dict[str, Any]) -> None:
    routes = _routes(spec)
    problems: list[str] = []
    for name, path in _android_paths().items():
        if path in OUTSIDE_THE_API:
            continue
        server_path = "/" + path
        if not any(r[1].match(server_path) for r in routes):
            problems.append(f"{name}: /{path} is not a server route")
    assert not problems, "\n".join(problems)


def test_every_android_call_uses_a_method_its_route_answers(spec: dict[str, Any]) -> None:
    routes = _routes(spec)
    paths = _android_paths()
    calls, unsettled = android_calls()
    assert not unsettled, "no HTTP method found for: " + ", ".join(unsettled)
    assert len(calls) > 100, "the reading found too few calls"
    problems: list[str] = []
    for method, name in sorted(calls):
        path = paths[name]
        if path in OUTSIDE_THE_API:
            continue
        answers = {m for _, regex, methods in routes if regex.match("/" + path) for m in methods}
        if method not in answers:
            problems.append(
                f"{method.upper()} {name} /{path} (the route answers {sorted(answers)})"
            )
    assert not problems, "\n".join(problems)


SEED_SCRIPT = ROOT / "scripts" / "seed_realistic.py"
SEED_CALL = re.compile(
    r'self\.(?:post|send)\(\s*f?"(/api/v1/[^"]+)"(?:[^\n]*"(GET|PATCH|PUT|DELETE)"\))?'
)


def test_every_route_the_realistic_seed_calls_is_a_server_route(spec: dict[str, Any]) -> None:
    # The seed went on posting to retired /manage routes and stopped at the first 405 (COORD-T1).
    routes = _routes(spec)
    calls = [
        (re.sub(r"\{[^}]*\}", "x", path), method)
        for path, method in SEED_CALL.findall(SEED_SCRIPT.read_text(encoding="utf-8"))
    ]
    assert len(calls) >= 5
    missing = [
        f"{method or 'POST'} {path}"
        for path, method in calls
        if not any(r[1].match(path) and (method or "POST").lower() in r[2] for r in routes)
    ]
    assert not missing, missing


def test_the_app_is_built_for_the_servers_api_revision() -> None:
    source = (
        ROOT / "android/app/src/main/kotlin/app/notesmcp/android/core/connectivity/ApiRevision.kt"
    ).read_text(encoding="utf-8")
    built_for = re.search(r"const val BUILT_FOR_API_REVISION = (\d+)", source)
    header = re.search(r'const val API_REVISION_HEADER = "([^"]+)"', source)
    assert built_for and int(built_for.group(1)) == API_REVISION, "raise both revisions together"
    assert header and header.group(1) == API_REVISION_HEADER


def test_the_app_names_projects_by_path_with_the_servers_separator() -> None:
    source = (
        ROOT / "android/app/src/main/kotlin/app/notesmcp/android/domain/project/ProjectTree.kt"
    ).read_text(encoding="utf-8")
    separator = re.search(r'const val SEPARATOR = "([^"]+)"', source)
    # One project written two ways (Today from the server, a picker on the phone) reads as two.
    assert separator and separator.group(1) == PATH_SEPARATOR
