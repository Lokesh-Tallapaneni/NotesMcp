"""Every refusal at the security edge has the one error shape, built by error_response."""

from __future__ import annotations

import json
import re
from pathlib import Path

from veloce import TestClient

from notesmcp.security.errors import error_response
from tests.web.conftest import client  # noqa: F401

SECURITY = Path(__file__).parents[2] / "src" / "notesmcp" / "security"


def test_only_error_response_builds_json_error_bodies() -> None:
    offenders = [
        f"{path.name}:{n}"
        for path in SECURITY.glob("*.py")
        if path.name != "errors.py"
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"\bJSONResponse\(", line)
    ]
    assert offenders == []


def test_a_gate_refusal_has_code_message_and_details() -> None:
    response = error_response("forbidden", "address not allowed", 403, extra={"error": "x"})
    assert response.status_code == 403
    body = response.body if isinstance(response.body, bytes) else bytes(response.body)
    assert json.loads(body) == {
        "code": "forbidden",
        "message": "address not allowed",
        "details": {},
        "error": "x",
    }


def test_a_missing_settings_session_is_the_documented_shape(client: TestClient) -> None:  # noqa: F811
    r = client.get("/api/v1/settings/api-keys")
    assert r.status_code == 401
    assert r.json() == {
        "code": "session_required",
        "message": "Sign in to Settings with the master key, or send an admin API key.",
        "details": {},
    }
