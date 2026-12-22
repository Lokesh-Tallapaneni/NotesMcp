"""The response every domain error class produces through the real app, pinned.

UPDATE_ERROR_BODIES=1 rewrites error_bodies.golden.json. A changed entry is a client-visible
change: only the reviewed status changes may appear in its diff.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import pkgutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from veloce import TestClient

import notesmcp
from notesmcp.core.errors import NotesMCPError
from notesmcp.web.app import create_app
from tests.mcp_server._helpers import make_service

GOLDEN = Path(__file__).with_name("error_bodies.golden.json")
BOOM = "/api/v1/__error-golden/{name}"


def _instances() -> dict[str, Callable[[], BaseException]]:
    """One instance per error class, keyed by qualified name; a new class needs an entry."""
    from notesmcp.adapters.http_base import RateLimitedError
    from notesmcp.core import errors as e
    from notesmcp.security.errors import Forbidden, SecurityError, SessionExpired
    from notesmcp.security.scope import ActionNotAllowedError, PersonKeyRequiredError, ScopeError
    from notesmcp.sources.todoist.client import SyncTokenRejected

    table: dict[str, Callable[[], BaseException]] = {
        "notesmcp.adapters.http_base.RateLimitedError": lambda: RateLimitedError(
            backend="github", message="rate limit spent"
        ),
        "notesmcp.sources.todoist.client.SyncTokenRejected": SyncTokenRejected,
        "notesmcp.core.errors.AdapterError": lambda: e.AdapterError(backend="notion", message="x"),
        "notesmcp.core.errors.DatabaseBusyError": lambda: e.DatabaseBusyError(
            backend="sqlite", message="x"
        ),
        "notesmcp.core.errors.AlreadyReviewedError": lambda: e.AlreadyReviewedError("done"),
        "notesmcp.core.errors.BlockedByDependenciesError": lambda: e.BlockedByDependenciesError(
            blocker_ids=("a", "b")
        ),
        "notesmcp.core.errors.ConfigError": lambda: e.ConfigError("notion auth failed"),
        "notesmcp.core.errors.ConflictError": lambda: e.ConflictError("clash"),
        "notesmcp.core.errors.DuplicateAskError": lambda: e.DuplicateAskError(
            "duplicate_ask: you sent the same message to Reviewer 2 min ago; it was not sent "
            "again. Wait for the answer instead of repeating it.",
            details={"post_id": "01JF1POST00000000000000001"},
        ),
        "notesmcp.core.errors.ConfirmRequiredError": lambda: e.ConfirmRequiredError(
            "this edit would break 2 record(s); confirm to apply it", details={"affected": 2}
        ),
        "notesmcp.core.errors.CredentialValidationError": lambda: e.CredentialValidationError(
            "token is required", source="github", field="token"
        ),
        "notesmcp.core.errors.CredentialsLockedError": lambda: e.CredentialsLockedError("locked"),
        "notesmcp.core.errors.CredentialsUnreadableError": lambda: e.CredentialsUnreadableError(
            "unreadable"
        ),
        "notesmcp.core.errors.CycleError": lambda: e.CycleError("loop"),
        "notesmcp.core.errors.HeldByRuleError": lambda: e.HeldByRuleError("no-deletes", "held"),
        "notesmcp.core.errors.NotConfiguredError": lambda: e.NotConfiguredError("notion"),
        "notesmcp.core.errors.NotFoundError": lambda: e.NotFoundError("gone"),
        "notesmcp.core.errors.RateLimitedError": lambda: e.RateLimitedError(
            "broadcasts", retry_after=7
        ),
        "notesmcp.core.errors.TooManySubscribersError": lambda: e.TooManySubscribersError(limit=4),
        "notesmcp.core.errors.RateLimitFloorReached": lambda: e.RateLimitFloorReached(
            source="github", remaining=3, floor=10
        ),
        "notesmcp.core.errors.ReadOnlyError": lambda: e.ReadOnlyError(
            source="github", item_id="i1"
        ),
        "notesmcp.core.errors.RecordValidationError": lambda: e.RecordValidationError(
            [{"path": "a", "rule": "type", "expected": "int", "received": "x", "options": []}]
        ),
        "notesmcp.core.errors.PageTooLargeError": lambda: e.PageTooLargeError(total=5, cap=100),
        "notesmcp.core.errors.PreconditionFailedError": lambda: e.PreconditionFailedError(
            resource_id="i1", current_updated_at="2026-01-01T00:00:00+00:00"
        ),
        "notesmcp.core.errors.ReviewNotAllowedError": lambda: e.ReviewNotAllowedError("own change"),
        "notesmcp.core.errors.NotCommentAuthorError": lambda: e.NotCommentAuthorError("not yours"),
        "notesmcp.core.errors.ReleaseVerificationError": lambda: e.ReleaseVerificationError(
            "NotesMCP-1.2.0-full.nupkg differs from the signed release manifest"
        ),
        "notesmcp.core.errors.LocalCallerRequiredError": lambda: e.LocalCallerRequiredError(
            "control the desktop app"
        ),
        "notesmcp.core.errors.LocalOnlyError": lambda: e.LocalOnlyError("create agents"),
        "notesmcp.core.errors.SignInRequiredError": lambda: e.SignInRequiredError("add an agent"),
        "notesmcp.core.errors.StaleWriteError": lambda: e.StaleWriteError(
            resource_id="i1", current_updated_at="2026-01-01T00:00:00+00:00"
        ),
        "notesmcp.core.errors.ValidationError": lambda: e.ValidationError(
            field="due", reason="bad"
        ),
        "notesmcp.security.errors.Forbidden": lambda: Forbidden(reason="origin"),
        "notesmcp.security.errors.SecurityError": lambda: SecurityError("refused"),
        "notesmcp.security.errors.SessionExpired": lambda: SessionExpired(next_path="/settings"),
        "notesmcp.security.scope.ScopeError": lambda: ScopeError(needed="write", actual="read"),
        "notesmcp.security.scope.ActionNotAllowedError": lambda: ActionNotAllowedError(
            "delete_item"
        ),
        "notesmcp.security.scope.PersonKeyRequiredError": lambda: PersonKeyRequiredError(
            "mint a person key"
        ),
    }
    table.update(_service_instances())
    return table


def _service_instances() -> dict[str, Callable[[], BaseException]]:
    from notesmcp.services import inbound_webhooks as webhooks
    from notesmcp.services import settings, sources
    from notesmcp.services.guards import UnknownSourceError

    return {
        "notesmcp.services.guards.UnknownSourceError": lambda: UnknownSourceError(
            "no source named 'nope'"
        ),
        "notesmcp.services.settings.PasswordRefused": lambda: settings.PasswordRefused(
            "new_password", "use at least 12 characters"
        ),
        "notesmcp.services.settings.RotationRefused": lambda: settings.RotationRefused("identical"),
        "notesmcp.services.sources.InvalidAttachmentId": lambda: sources.InvalidAttachmentId(
            "expected a UUID"
        ),
        "notesmcp.services.sources.AttachmentFetchFailed": lambda: sources.AttachmentFetchFailed(
            "upstream fetch failed"
        ),
        "notesmcp.services.sources.AttachmentsUnsupported": lambda: sources.AttachmentsUnsupported(
            "local has no attachments to fetch"
        ),
        "notesmcp.services.sources.AttachmentSourceUnconfigured": lambda: (
            sources.AttachmentSourceUnconfigured("notion source not configured")
        ),
        "notesmcp.services.inbound_webhooks.WebhookRefused": lambda: webhooks.WebhookRefused(
            "bad sig"
        ),
        "notesmcp.services.inbound_webhooks.WebhookTooLarge": lambda: webhooks.WebhookTooLarge(
            "body exceeds 5 bytes", {"limit": 5}
        ),
        "notesmcp.services.inbound_webhooks.WebhookSourceUnconfigured": lambda: (
            webhooks.WebhookSourceUnconfigured("source 'github' unconfigured")
        ),
        "notesmcp.services.inbound_webhooks.WebhookSecretRequired": lambda: (
            webhooks.WebhookSecretRequired("set it", {"source": "github"})
        ),
    }


def _qualname(cls: type) -> str:
    return f"{cls.__module__}.{cls.__name__}"


def _domain_errors() -> set[str]:
    for info in pkgutil.walk_packages(notesmcp.__path__, "notesmcp."):
        importlib.import_module(info.name)
    found: set[type] = set()
    stack = list(NotesMCPError.__subclasses__())
    while stack:
        cls = stack.pop()
        if cls not in found:
            found.add(cls)
            stack.extend(cls.__subclasses__())
    return {_qualname(c) for c in found if c.__module__.startswith("notesmcp.")}


@pytest.fixture
def client() -> Iterator[TestClient]:
    svc = asyncio.run(make_service())
    app = create_app(service=svc)
    instances = _instances()

    @app.get(BOOM, include_in_schema=False)
    async def boom(name: str) -> dict[str, str]:
        raise instances[name]()

    yield TestClient(app)
    asyncio.run(svc.cache.close())


def _observed(client: TestClient, name: str) -> dict[str, Any]:
    response = client.get(BOOM.format(name=name), follow_redirects=False)
    if 300 <= response.status_code < 400:
        return {"status": response.status_code, "location": response.headers.get("location")}
    try:
        body: Any = response.json()
    except ValueError:
        body = None
    return {"status": response.status_code, "body": body}


def test_every_domain_error_has_an_instance() -> None:
    assert _domain_errors() <= set(_instances())


def test_error_bodies_match_the_golden(client: TestClient) -> None:
    observed = {name: _observed(client, name) for name in sorted(_instances())}
    if os.environ.get("UPDATE_ERROR_BODIES") == "1":
        GOLDEN.write_text(json.dumps(observed, indent=2) + "\n", encoding="utf-8", newline="\n")
    assert observed == json.loads(GOLDEN.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("name", "status", "code"),
    [
        ("notesmcp.core.errors.ConfigError", 503, "config_error"),
        ("notesmcp.core.errors.CredentialsLockedError", 503, "credentials_locked"),
        ("notesmcp.core.errors.CredentialsUnreadableError", 503, "credentials_unreadable"),
        ("notesmcp.core.errors.RateLimitFloorReached", 503, "ratelimit_floor"),
        ("notesmcp.core.errors.CredentialValidationError", 422, "credential_validation"),
    ],
)
def test_the_errors_that_answered_a_bare_500_have_a_status(
    client: TestClient, name: str, status: int, code: str
) -> None:
    observed = _observed(client, name)
    assert (observed["status"], observed["body"]["code"]) == (status, code)


def test_a_credential_validation_error_names_the_field(client: TestClient) -> None:
    body = _observed(client, "notesmcp.core.errors.CredentialValidationError")["body"]
    assert body["details"]["field"] == "token"


def test_the_security_errors_keep_their_own_handlers(client: TestClient) -> None:
    """The handler on NotesMCPError must not shadow the more specific ones (nearest in the MRO)."""
    forbidden = _observed(client, "notesmcp.security.errors.Forbidden")
    expired = _observed(client, "notesmcp.security.errors.SessionExpired")
    scope = _observed(client, "notesmcp.security.scope.ScopeError")
    assert forbidden == {
        "status": 403,
        "body": {"code": "forbidden", "message": "origin", "details": {}},
    }
    assert expired["status"] == 303 and expired["location"].startswith("/settings/login")
    assert scope["body"]["code"] == "insufficient_scope" and scope["status"] == 403


def test_a_refused_rotation_answers_the_same_validation_body(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from tests.web.test_master_key_rotation_route import _authed_client

    rotating, _ = _authed_client(monkeypatch, tmp_path)
    response = rotating.post(
        "/api/v1/settings/master-key",
        json={"current": "WRONG", "new_key": "newpass-12345", "confirm": "newpass-12345"},
    )
    reason = "current master key did not match"
    assert (response.status_code, response.json()) == (
        422,
        {
            "code": "validation",
            "message": f"current: {reason}",
            "details": {"field": "current", "reason": reason},
        },
    )


def test_a_refused_password_answers_the_same_validation_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.web.test_sign_in_password import API, _signed_in

    signed_in, _ = _signed_in(monkeypatch)
    response = signed_in.put(API, json={"new_password": "short", "confirm": "short"})
    body = response.json()
    assert response.status_code == 422 and body["code"] == "validation"
    assert body["message"] == body["details"]["reason"] == "Use at least 10 characters."
    assert body["details"]["field"] == "new_password"
