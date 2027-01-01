"""Project-rooted exception hierarchy.

All domain errors subclass ``NotesMCPError`` and live in this module. The MCP
tool handler and the web error handler both map every subclass to a stable
``{code, message}`` shape — they cannot dispatch on backends' native
exceptions, which is why adapters MUST translate at their own boundary.

Aggregator- and credentials-layer errors previously lived in separate
modules; F2b consolidated them here so ``core`` has no reason to import
outward and the PEP 562 ``__getattr__`` circular-import workaround could be
retired.
"""

from collections.abc import Mapping, Sequence
from typing import Any, ClassVar


class NotesMCPError(Exception):
    """Base class for all NotesMCP domain errors.

    Each concrete subclass declares its wire ``code`` and HTTP ``status``; ``details()`` is the
    optional structured payload sent next to the message.
    """

    code: ClassVar[str]
    status: ClassVar[int]

    def details(self) -> dict[str, Any]:
        """Structured context for the ``details`` field of the error body."""
        return {}


class NotFoundError(NotesMCPError):
    """Requested entity does not exist."""

    code: ClassVar[str] = "not_found"
    status: ClassVar[int] = 404


class ConflictError(NotesMCPError):
    """Operation would violate uniqueness or ambiguity constraint."""

    code: ClassVar[str] = "conflict"
    status: ClassVar[int] = 409

    def __init__(self, *args: object, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(*args)
        self._details = dict(details or {})

    def details(self) -> dict[str, Any]:
        return dict(self._details)


class ConfirmRequiredError(ConflictError):
    """The change is allowed but has consequences; repeat it with ``confirm`` to apply it."""

    code: ClassVar[str] = "confirm_required"


class AlreadyReviewedError(ConflictError):
    """The change was accepted or reverted already; clients can treat it as done."""

    code: ClassVar[str] = "already_reviewed"


class DuplicateAskError(ConflictError):
    """An agent sent the same message to the same agents a moment ago; it was not sent again.

    ``details`` carries ``post_id``, the earlier message.
    """

    code: ClassVar[str] = "duplicate_ask"


class StaleWriteError(ConflictError):
    """The resource changed since the caller read it (``expected_updated_at`` no longer matches).

    ``kind`` names the resource (item, project, record); ``details`` carries ``<kind>_id``.
    ``current`` is what the caller needs of the version that stands, added to ``details``.
    """

    code: ClassVar[str] = "stale_write"

    def __init__(
        self,
        *,
        resource_id: str,
        current_updated_at: str | None,
        kind: str = "item",
        current: Mapping[str, Any] | None = None,
    ) -> None:
        self.current = dict(current or {})
        self.resource_id = resource_id
        self.kind = kind
        self.current_updated_at = current_updated_at
        super().__init__(
            f"{kind} {resource_id} changed since you read it "
            f"(updated_at is {current_updated_at or 'unknown'}); re-read and retry"
        )

    def details(self) -> dict[str, Any]:
        return {
            f"{self.kind}_id": self.resource_id,
            "current_updated_at": self.current_updated_at,
            **self.current,
        }

    def as_precondition(self) -> "PreconditionFailedError":
        """The same refusal for a caller that sent ``If-Match`` (a 412, not a 409)."""
        return PreconditionFailedError(
            resource_id=self.resource_id,
            current_updated_at=self.current_updated_at,
            kind=self.kind,
            current=self.current,
        )


class PreconditionFailedError(StaleWriteError):
    """The ``If-Match`` ETag the caller sent no longer matches the resource."""

    code: ClassVar[str] = "precondition_failed"
    status: ClassVar[int] = 412


class ValidationError(NotesMCPError):
    """Boundary validation failed for a specific field."""

    code: ClassVar[str] = "validation"
    status: ClassVar[int] = 422

    def __init__(self, *, field: str, reason: str) -> None:
        self.field = field
        self.reason = reason
        # A sentence is shown as is; a fragment ("must not be empty") needs its field.
        is_sentence = reason[:1].isupper() and reason.rstrip().endswith(".")
        super().__init__(reason if is_sentence else f"{field}: {reason}")

    def details(self) -> dict[str, Any]:
        return {"field": self.field, "reason": self.reason}


class PageTooLargeError(ValidationError):
    """A page of results would exceed the response size cap; a smaller page would not."""

    code: ClassVar[str] = "page_too_large"

    def __init__(self, *, total: int, cap: int) -> None:
        self.total = total
        self.cap = cap
        super().__init__(
            field="limit",
            reason=f"the page would be over {cap} characters; add a filter, lower the limit, "
            "or select fewer fields",
        )

    def details(self) -> dict[str, Any]:
        return {**super().details(), "total": self.total, "cap": self.cap}


class UnreadableFileError(ValidationError):
    """An attachment whose content cannot be shown; ``details.file`` says what it is and its URL."""

    code: ClassVar[str] = "unreadable_file"

    def __init__(self, *, reason: str, file: Mapping[str, Any]) -> None:
        self.file = dict(file)
        super().__init__(field="attachment_id", reason=reason)

    def details(self) -> dict[str, Any]:
        return {**super().details(), "file": self.file}


class RecordValidationError(ValidationError):
    """A record or record type broke its rules; ``errors`` holds every problem found."""

    code: ClassVar[str] = "record_invalid"

    def __init__(self, errors: Sequence[Mapping[str, Any]]) -> None:
        self.errors: tuple[dict[str, Any], ...] = tuple(dict(e) for e in errors)
        first = self.errors[0] if self.errors else {}
        more = f" (and {len(self.errors) - 1} more)" if len(self.errors) > 1 else ""
        got = f", got {first['received']}" if first.get("received") is not None else ""
        reason = f"{first.get('rule', 'invalid')}: expected {first.get('expected')}{got}{more}"
        super().__init__(field=str(first.get("path", "record")), reason=reason)

    def details(self) -> dict[str, Any]:
        return {"errors": list(self.errors)}

    @classmethod
    def single(
        cls,
        path: str,
        rule: str,
        expected: Any,
        received: Any = None,
        options: Sequence[Any] = (),
    ) -> "RecordValidationError":
        """One problem in the standard error shape."""
        error = {
            "path": path,
            "rule": rule,
            "expected": expected,
            "received": received,
            "options": list(options),
        }
        return cls([error])


class CycleError(NotesMCPError):
    """Operation would create a cycle in project tree or dependency graph."""

    code: ClassVar[str] = "cycle_detected"
    status: ClassVar[int] = 409


class BlockedByDependenciesError(NotesMCPError):
    """Task cannot be marked done because blockers are unresolved."""

    code: ClassVar[str] = "blocked_by_dependencies"
    status: ClassVar[int] = 409

    def __init__(self, *, blocker_ids: tuple[str, ...]) -> None:
        self.blocker_ids = blocker_ids
        count = len(blocker_ids)
        super().__init__(
            f"It waits on {count} {'task that is' if count == 1 else 'tasks that are'} not done."
        )

    def details(self) -> dict[str, Any]:
        return {"blocker_ids": list(self.blocker_ids)}


class AdapterError(NotesMCPError):
    """Storage backend failed."""

    code: ClassVar[str] = "adapter_error"
    status: ClassVar[int] = 503

    def __init__(self, *, backend: str, message: str, driver_detail: str | None = None) -> None:
        self.backend = backend
        # The database's own words, for the server's log and an upgrade report; never sent.
        self.driver_detail = driver_detail
        super().__init__(f"[{backend}] {message}")

    def details(self) -> dict[str, Any]:
        return {"backend": self.backend}


class DatabaseBusyError(AdapterError):
    """Another process holds the database's write lock past the wait; the caller may retry.

    On SQLite the web server and stdio MCP sessions share one file, so one long write can keep
    another process waiting; on Postgres one server holds the database.
    """

    code: ClassVar[str] = "database_busy"
    status: ClassVar[int] = 503
    retry_after: ClassVar[int] = 2

    def details(self) -> dict[str, Any]:
        return {**super().details(), "retry_after": self.retry_after}


class HeldByRuleError(NotesMCPError):
    """An agent's change was stopped by one of the owner's agent rules."""

    code: ClassVar[str] = "held_by_rule"
    status: ClassVar[int] = 403

    def __init__(self, rule: str, message: str) -> None:
        self.rule = rule
        super().__init__(message)

    def details(self) -> dict[str, Any]:
        return {"rule": self.rule}


class ReviewNotAllowedError(NotesMCPError):
    """The caller may not accept or revert this change (for example, its own)."""

    code: ClassVar[str] = "review_not_allowed"
    status: ClassVar[int] = 403


class NotCommentAuthorError(NotesMCPError):
    """Only a comment's author (or the owner) may edit or delete it."""

    code: ClassVar[str] = "not_comment_author"
    status: ClassVar[int] = 403


class LocalCallerRequiredError(NotesMCPError):
    """Only a program on this computer may do this (the desktop app's own controls)."""

    code: ClassVar[str] = "local_caller_required"
    status: ClassVar[int] = 403

    def __init__(self, action: str) -> None:
        self.action = action
        super().__init__(f"only NotesMCP on this computer may {action}")

    def details(self) -> dict[str, Any]:
        return {"action": self.action}


class SignInRequiredError(NotesMCPError):
    """Sign in or send a key: with agents running here, a call from this computer is not you."""

    code: ClassVar[str] = "session_required"
    status: ClassVar[int] = 401

    def __init__(self, action: str) -> None:
        self.action = action
        super().__init__(
            f"Sign in to {action}: agents can run commands on this computer, so NotesMCP needs "
            "your sign-in (master key or password) or an API key, not just a call from here."
        )

    def details(self) -> dict[str, Any]:
        return {"action": self.action}


class LocalOnlyError(LocalCallerRequiredError):
    """A person may do this only on the computer the server runs on, never from another device."""

    code: ClassVar[str] = "local_only"

    def __init__(self, action: str) -> None:
        self.action = action
        NotesMCPError.__init__(
            self,
            f"You can {action} only on the computer NotesMCP runs on; "
            "open the dashboard there to do it.",
        )


class SignedInOnlyError(LocalOnlyError):
    """A person may do this on the server's computer, or elsewhere only signed in to the web pages
    (an API key from another device may not)."""

    def __init__(self, action: str) -> None:
        self.action = action
        NotesMCPError.__init__(
            self,
            f"You can {action} only on the computer NotesMCP runs on, "
            "or signed in to its web dashboard; open the dashboard to do it.",
        )


class ReleaseVerificationError(NotesMCPError):
    """An update or download did not match the signed release manifest; it is not used."""

    code: ClassVar[str] = "update_not_trusted"
    status: ClassVar[int] = 409

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(f"update refused: {reason}")

    def details(self) -> dict[str, Any]:
        return {"reason": self.reason}


class ConfigError(NotesMCPError):
    """Required configuration is missing or invalid (at startup, or a source refused it).

    The message reaches API and MCP callers: never put upstream response bodies in it.
    """

    code: ClassVar[str] = "config_error"
    status: ClassVar[int] = 503


# ---------------------------------------------------------------------------
# Aggregator-layer errors (consolidated from aggregator/errors.py per F2b)
# ---------------------------------------------------------------------------


class ReadOnlyError(NotesMCPError):
    """Raised when a write is attempted on an item that came from a remote source.

    Which remote writes a provider takes comes from its registry capabilities. The MCP exception
    handler maps this to ``{code: 'read_only', message: ...}`` in tool
    responses; over HTTP it is a 409 (the item's state refuses the write).
    """

    code: ClassVar[str] = "read_only"
    status: ClassVar[int] = 409

    def __init__(self, *, source: str, item_id: str, message: str | None = None) -> None:
        self.source = source
        self.item_id = item_id
        super().__init__(
            message or f"item {item_id} belongs to source={source!r} and cannot be changed here"
        )

    def details(self) -> dict[str, Any]:
        return {"source": self.source, "item_id": self.item_id}


class RateLimitFloorReached(NotesMCPError):
    """A source refused a sync because its rate-limit budget is at/below the floor.

    Background sync swallows this at INFO level; manual sync surfaces it so
    the operator sees why the sync was skipped.
    """

    code: ClassVar[str] = "ratelimit_floor"
    status: ClassVar[int] = 503

    def __init__(self, *, source: str, remaining: int, floor: int) -> None:
        self.source = source
        self.remaining = remaining
        self.floor = floor
        super().__init__(
            f"source {source!r} skipped: rate-limit remaining={remaining} <= floor={floor}"
        )

    def details(self) -> dict[str, Any]:
        return {"source": self.source, "remaining": self.remaining, "floor": self.floor}


class RateLimitedError(NotesMCPError):
    """One caller asked for an expensive operation too often; retry after ``retry_after`` s."""

    code: ClassVar[str] = "rate_limited"
    status: ClassVar[int] = 429

    def __init__(self, what: str, *, retry_after: int) -> None:
        super().__init__(f"too many {what}; try again in {retry_after} s")
        self.retry_after = retry_after

    def details(self) -> dict[str, Any]:
        return {"retry_after": self.retry_after}


class TooManySubscribersError(NotesMCPError):
    """The live-event stream is at its subscriber cap; the client should try again later."""

    code: ClassVar[str] = "too_many_subscribers"
    status: ClassVar[int] = 503

    def __init__(self, *, limit: int, retry_after: int = 30) -> None:
        super().__init__(f"sse subscriber cap reached ({limit}); try again shortly")
        self.limit = limit
        self.retry_after = retry_after

    def details(self) -> dict[str, Any]:
        return {"max": self.limit, "retry_after": self.retry_after}


# ---------------------------------------------------------------------------
# Credentials-layer errors (consolidated from credentials/errors.py per F2b)
# ---------------------------------------------------------------------------


class CredentialsLockedError(NotesMCPError):
    """Master key unavailable; credential store cannot be read or written."""

    code: ClassVar[str] = "credentials_locked"
    status: ClassVar[int] = 503


class CredentialsUnreadableError(CredentialsLockedError):
    """A saved credential cannot be decrypted with the current master key (lost or replaced key)."""

    code: ClassVar[str] = "credentials_unreadable"


class CredentialValidationError(NotesMCPError):
    """A credential failed schema validation (missing required, wrong shape)."""

    code: ClassVar[str] = "credential_validation"
    status: ClassVar[int] = 422

    def __init__(self, message: str, *, source: str, field: str) -> None:
        super().__init__(message)
        self.source = source
        self.field = field

    def details(self) -> dict[str, Any]:
        return {"source": self.source, "field": self.field}


class NotConfiguredError(NotesMCPError):
    """Operation attempted on a source whose required credentials are not set."""

    code: ClassVar[str] = "source_not_configured"
    status: ClassVar[int] = 409

    def __init__(self, source: str) -> None:
        super().__init__(f"source {source!r} has no credentials configured")
        self.source = source

    def details(self) -> dict[str, Any]:
        return {"source": self.source}


def describe_failure(exc: BaseException, *, what: str) -> str:
    """What a page may show about a failure: our own errors' text; any other error's text may
    carry a credential, a signed URL or a path, so only its type (the log keeps the rest)."""
    if isinstance(exc, NotesMCPError):
        return str(exc)
    return f"{what} failed: {type(exc).__name__}"


def error_body(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    """The one error body every surface answers with: ``{code, message, details}``."""
    return {"code": code, "message": message, "details": details or {}}


class UnknownSourceError(NotesMCPError):
    """A route names a source no provider has."""

    code: ClassVar[str] = "unknown_source"
    status: ClassVar[int] = 404


class InvalidAttachmentId(NotesMCPError):
    """The attachment id is not one the provider issues."""

    code: ClassVar[str] = "invalid_attachment_id"
    status: ClassVar[int] = 400


class AttachmentsUnsupported(NotesMCPError):
    """The provider has no attachments to fetch."""

    code: ClassVar[str] = "attachments_unsupported"
    status: ClassVar[int] = 501


class AttachmentFetchFailed(NotesMCPError):
    """The provider refused or failed the attachment download."""

    code: ClassVar[str] = "attachment_fetch_failed"
    status: ClassVar[int] = 502


class WebhookRefused(NotesMCPError):
    """The source did not accept the delivery; ``extra`` is the body's ``details``."""

    code: ClassVar[str] = "webhook_rejected"
    status: ClassVar[int] = 400

    def __init__(self, message: str, extra: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.extra = extra or {}

    def details(self) -> dict[str, Any]:
        return dict(self.extra)


class WebhookTooLarge(WebhookRefused):
    """The delivery body is over the size limit."""

    code: ClassVar[str] = "webhook_too_large"
    status: ClassVar[int] = 413


class WebhookSecretRequired(WebhookRefused):
    """The source declares a webhook secret and none is set."""

    code: ClassVar[str] = "webhook_secret_required"
    status: ClassVar[int] = 503


class PasswordRefused(ValidationError):
    """A sign-in password change that must not proceed; ``field`` names the form field."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(field=field, reason=reason)


class RotationRefused(ValidationError):
    """A master-key rotation request that must not proceed; ``kind`` says why (current_mismatch,
    empty_or_unconfirmed, identical, from_environment) and ``reason`` how the form says it."""

    def __init__(self, kind: str, reason: str) -> None:
        self.kind = kind
        field = "current" if kind in {"current_mismatch", "from_environment"} else "new_key"
        super().__init__(field=field, reason=reason)


__all__ = [
    "AdapterError",
    "AlreadyReviewedError",
    "AttachmentFetchFailed",
    "AttachmentsUnsupported",
    "BlockedByDependenciesError",
    "ConfigError",
    "ConfirmRequiredError",
    "ConflictError",
    "CredentialValidationError",
    "CredentialsLockedError",
    "CredentialsUnreadableError",
    "CycleError",
    "DatabaseBusyError",
    "DuplicateAskError",
    "HeldByRuleError",
    "InvalidAttachmentId",
    "LocalCallerRequiredError",
    "LocalOnlyError",
    "NotCommentAuthorError",
    "NotConfiguredError",
    "NotFoundError",
    "NotesMCPError",
    "PageTooLargeError",
    "PasswordRefused",
    "PreconditionFailedError",
    "RateLimitFloorReached",
    "RateLimitedError",
    "ReadOnlyError",
    "RecordValidationError",
    "ReleaseVerificationError",
    "ReviewNotAllowedError",
    "RotationRefused",
    "SignInRequiredError",
    "SignedInOnlyError",
    "StaleWriteError",
    "TooManySubscribersError",
    "UnknownSourceError",
    "UnreadableFileError",
    "ValidationError",
    "WebhookRefused",
    "WebhookSecretRequired",
    "WebhookTooLarge",
    "describe_failure",
    "error_body",
]
