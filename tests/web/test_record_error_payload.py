"""A record validation failure is served with every error, a plain one keeps its old payload."""

from __future__ import annotations

from typing import Any

from veloce import TestClient, Veloce

from notesmcp.core.errors import RecordValidationError, ValidationError
from notesmcp.web.errors import register_error_handlers

ERRORS = [
    {"path": "title", "rule": "required", "expected": "a value", "received": None, "options": []},
    {"path": "status", "rule": "one_of", "expected": "a", "received": "x", "options": ["a", "b"]},
]


def _client() -> TestClient:
    app = Veloce()
    register_error_handlers(app)

    @app.get("/record")
    async def record() -> dict[str, Any]:
        raise RecordValidationError(ERRORS)

    @app.get("/plain")
    async def plain() -> dict[str, Any]:
        raise ValidationError(field="level", reason="must be one of low, high")

    return TestClient(app)


def test_record_validation_error_is_served_with_all_errors() -> None:
    response = _client().get("/record")
    body = response.json()
    assert response.status_code == 422
    assert body["code"] == "record_invalid"
    assert body["details"]["errors"] == ERRORS


def test_plain_validation_error_payload_is_unchanged() -> None:
    response = _client().get("/plain")
    assert response.status_code == 422
    assert response.json()["details"] == {"field": "level", "reason": "must be one of low, high"}
