"""The error codes the phone maps (``android/fixtures/error_codes.json``) are the server's.

A new code fails here until the fixture lists it, and Android's ``ErrorMapperCodesTest`` then
fails until the app maps it to a deliberate error rather than a bare "bad response".
"""

from __future__ import annotations

import json
from pathlib import Path

from veloce import TestClient

from notesmcp.core.limits import MAX_REQUEST_BYTES
from notesmcp.mcp_surface import ERROR_CODES

FIXTURE = Path(__file__).resolve().parents[2] / "android" / "fixtures" / "error_codes.json"


def test_the_fixture_lists_every_code_the_server_answers_with() -> None:
    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))["codes"]
    assert recorded == dict(sorted(ERROR_CODES.items()))


def test_a_body_over_the_limit_names_the_limit(client: TestClient) -> None:
    # The phone says how large a request may be; it read "bad response, HTTP 413" before.
    r = client.post(
        "/api/v1/items",
        content=b"x" * (MAX_REQUEST_BYTES + 1),
        headers={"Content-Type": "application/json", "X-Requested-With": "NotesMCP"},
    )
    assert r.status_code == 413
    assert (r.json()["code"], r.json()["details"]["limit_bytes"]) == (
        "too_large",
        MAX_REQUEST_BYTES,
    )
