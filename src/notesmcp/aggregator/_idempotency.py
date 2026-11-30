"""Idempotency keys and request fingerprints shared by the write collaborators."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ProjectId
from notesmcp.core.models import require_text
from notesmcp.security.scope import current_actor


def validate_idempotency_key(key: str) -> str:
    """Keys are short opaque strings chosen by the caller, stored per API key.

    The caller's key prefix is part of the stored key, so two API keys reusing the same string
    never see each other's results.
    """
    cleaned = require_text(key, "idempotency_key").strip()
    if not cleaned or len(cleaned) > 200:
        raise ValidationError(field="idempotency_key", reason="must be 1-200 characters")
    actor = current_actor()
    return f"{actor.prefix}:{cleaned}" if actor is not None else cleaned


def _fingerprint(fields: dict[str, Any]) -> str:
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _project_request_hash(*, name: str, parent_id: ProjectId | None) -> str:
    """Fingerprint of a project create; surrounding whitespace in the name does not count."""
    return _fingerprint(
        {"name": name.strip(), "parent_id": str(parent_id) if parent_id is not None else None}
    )
