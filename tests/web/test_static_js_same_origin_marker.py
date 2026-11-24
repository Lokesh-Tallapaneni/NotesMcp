"""Every dashboard write carries the same-origin marker a cookie-signed-in browser needs."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from veloce import TestClient

STATIC = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static"
MARKER = "X-Requested-With"
_READ_ONLY_METHOD = re.compile(r"""method\s*:\s*["']GET["']\s*[,}]""")


def _call_args(text: str, start: int) -> str:
    """The argument text of the call whose opening parenthesis is at ``start``."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[start + 1 : i]
    raise AssertionError("unbalanced fetch call")


def _resolve(text: str, args: str) -> str:
    """Append the definitions of identifiers passed as options or headers (``fetch(url, init)``)."""
    names = re.findall(r"(?:,\s*|headers\s*:\s*)([A-Za-z_$][\w$]*)\s*(?=[,)}]|$)", args)
    found = [args]
    for name in names:
        m = re.search(rf"(?:var|let|const)\s+{re.escape(name)}\s*=\s*\{{", text)
        if m:
            found.append(_call_args(text.replace("{", "(").replace("}", ")"), m.end() - 1))
    return "\n".join(found)


def _changes_data(call: str) -> bool:
    has_method = "method" in call or "body" in call
    return has_method and not _READ_ONLY_METHOD.search(call)


def _fetch_calls() -> list[tuple[str, str]]:
    calls = []
    for path in sorted(STATIC.glob("*.js")):
        if path.name.endswith(".min.js"):
            continue
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r"\bfetch\s*\(", text):
            args = _call_args(text, m.end() - 1)
            calls.append(
                (f"{path.name}:{text.count(chr(10), 0, m.start()) + 1}", _resolve(text, args))
            )
    return calls


def test_every_network_call_lives_in_the_shared_helper() -> None:
    """ds.js (NM.api, NM.upload) is the only place that talks to the server."""
    assert {where.split(":")[0] for where, _ in _fetch_calls()} == {"ds.js"}
    others = [
        p.name
        for p in STATIC.glob("*.js")
        if p.name not in {"ds.js", "htmx.min.js"}
        and "XMLHttpRequest" in p.read_text(encoding="utf-8")
    ]
    assert others == []


@pytest.mark.parametrize(("where", "call"), _fetch_calls(), ids=[w for w, _ in _fetch_calls()])
def test_every_data_changing_fetch_sends_the_same_origin_marker(where: str, call: str) -> None:
    if _changes_data(call):
        # NM.requestHeaders() carries the marker for ds.js (checked below).
        assert MARKER in call or "NM.requestHeaders()" in call, (
            f"{where} changes data without {MARKER}"
        )


@pytest.mark.parametrize(
    ("call", "flagged"),
    [
        ('"/x", {method: "POST", body: "{}"}', True),
        ('"/x", {method: "DELETE"}', True),
        ('"/x", {method: "GET", headers: {}}', False),
        ('"/x", {headers: {Accept: "application/json"}}', False),
    ],
)
def test_the_scan_tells_writes_from_reads(call: str, flagged: bool) -> None:
    assert _changes_data(call) is flagged


def test_every_page_carries_the_csrf_meta_for_a_signed_in_session(
    authed_client: TestClient,
) -> None:
    for page in ("/today", "/tasks", "/settings"):
        html = authed_client.get(page).text
        token = re.search(r'<meta name="csrf" content="([^"]+)">', html)
        assert token and token.group(1), page


def test_the_shared_header_builder_carries_the_marker() -> None:
    ds = (STATIC / "ds.js").read_text(encoding="utf-8")
    body = ds[ds.index("NM.requestHeaders = function") :]
    assert MARKER in body[: body.index("};")]
