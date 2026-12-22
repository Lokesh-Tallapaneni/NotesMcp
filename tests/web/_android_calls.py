"""The (HTTP method, Endpoints name) pairs the Android app's API classes send.

Read from the Kotlin sources under ``android/``. An ``Endpoints.X`` takes the method of the call
whose parentheses hold it (``client.patch(Endpoints.project(id), ...)``); else the one method its
function sends; else, for a function that only builds a path, the methods of the calls that use
it; an OkHttp ``Request.Builder()`` given no method sends GET. A reference none of these settle
is reported, so a new way of calling cannot slip past the contract test unchecked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

REMOTE = (
    Path(__file__).resolve().parents[2]
    / "android/app/src/main/kotlin/app/notesmcp/android/data/remote"
)

# ApiClient's calls (always ``client.x(``) and the API classes' private helpers that wrap them.
_CLIENT_CALLS = {
    "get": "get",
    "download": "get",
    "post": "post",
    "put": "put",
    "patch": "patch",
    "delete": "delete",
}
_HELPERS = {"postJson": "post", "action": "post", "update": "patch", "delete": "delete"}
_FUNCTION = re.compile(
    r"^\s*(?:override\s+)?(?:private\s+)?(?:suspend\s+)?fun\s+(?:<[^>]*>\s*)?(\w+)", re.M
)
_REF = re.compile(r"Endpoints\.(\w+)(\()?")
_OKHTTP_METHOD = re.compile(r"\.(post|put|patch|delete|method)\(")
_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)


@dataclass(frozen=True, slots=True)
class _Function:
    name: str
    body: str


def _method_of_call(body: str, open_paren: int) -> str | None:
    """The HTTP method of the call whose ``(`` is at ``open_paren``, if it is a known call."""
    head = body[max(0, open_paren - 40) : open_paren]
    found = re.search(r"(\.?)(\w+)\s*$", head)
    if not found:
        return None
    dotted, name = found.group(1), found.group(2)
    if dotted and head[: found.start()].endswith("client") and name in _CLIENT_CALLS:
        return _CLIENT_CALLS[name]
    if not dotted and name in _HELPERS:
        return _HELPERS[name]
    return None


def _enclosing_method(body: str, at: int) -> str | None:
    """The method of the innermost known call whose parentheses hold position ``at``."""
    depth = 0
    for i in range(at - 1, -1, -1):
        if body[i] == ")":
            depth += 1
        elif body[i] == "(":
            if depth:
                depth -= 1
            elif (method := _method_of_call(body, i)) is not None:
                return method
    return None


def _methods_sent(body: str) -> set[str]:
    sent = {m for i, ch in enumerate(body) if ch == "(" and (m := _method_of_call(body, i))}
    if "Request.Builder()" in body and not _OKHTTP_METHOD.search(body):
        sent.add("get")
    return sent


def _functions(text: str) -> list[_Function]:
    marks = list(_FUNCTION.finditer(text))
    ends = [m.start() for m in marks[1:]] + [len(text)] * bool(marks)
    return [
        _Function(m.group(1), text[m.start() : end]) for m, end in zip(marks, ends, strict=True)
    ]


def _callers_methods(functions: list[_Function], helper: str) -> set[str]:
    """The methods sent with the path a helper returns, by the functions that call it."""
    found: set[str] = set()
    for fn in functions:
        for use in re.finditer(rf"\b{helper}\(", fn.body):
            if fn.name != helper and (method := _enclosing_method(fn.body, use.start())):
                found.add(method)
    return found


def android_calls() -> tuple[set[tuple[str, str]], list[str]]:
    """Every (method, Endpoints name) sent, and the references no method could be found for."""
    calls: set[tuple[str, str]] = set()
    unsettled: list[str] = []
    for source in sorted(REMOTE.glob("*.kt")):
        if source.name == "Endpoints.kt":
            continue
        code = _COMMENT.sub(lambda m: " " * len(m.group()), source.read_text(encoding="utf-8"))
        functions = _functions(code)
        for fn in functions:
            sent = _methods_sent(fn.body)
            for ref in _REF.finditer(fn.body):
                name = ref.group(1) + ("()" if ref.group(2) else "")
                method = _enclosing_method(fn.body, ref.start())
                methods = {method} if method else sent if len(sent) == 1 else set()
                if not methods and not sent:
                    methods = _callers_methods(functions, fn.name)
                if not methods:
                    unsettled.append(f"{source.name}: Endpoints.{name} in {fn.name}")
                calls |= {(m, name) for m in methods}
    return calls, unsettled
