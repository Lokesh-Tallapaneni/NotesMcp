"""A source's stored sign-in: save (tested against the provider first) or remove it.

HTTP only, gated by ``SettingsAuthMiddleware`` like a settings route; the Settings page lists the
sources and their fields (``GET /settings/sources``).
"""

from __future__ import annotations

import logging
from typing import Annotated

from veloce import APIRouter, Body

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ConfigError, ValidationError
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.services import sources as source_service
from notesmcp.services.guards import require_source
from notesmcp.web.deps import Agg, needs_person, needs_scope
from notesmcp.web.schemas import (
    DisconnectSourceResponse,
    EnvOverrideResponse,
    SaveSourceResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/sources", tags=["sources"])


# Another account's token would send what agents write somewhere else, so a person decides.
@router.put(
    "/{name}/credentials",
    dependencies=[needs_scope("admin"), needs_person("change a source's sign-in")],
)
async def settings_save_source(
    svc: Agg,
    name: str,
    values: Annotated[dict[str, str], Body(embed=True)],
    clear: Annotated[list[str] | None, Body(None, embed=True)] = None,
) -> SaveSourceResponse:
    """Test the credentials against the provider, store them, and rebuild the source.

    A blank value keeps the stored one; an optional field listed in ``clear`` is removed.
    """
    schema = _editable_schema(svc, name)
    to_clear = frozenset(_fields_to_clear(schema, values, clear or []))
    saved = await source_service.save_credentials(svc, schema, values, to_clear=to_clear)
    return SaveSourceResponse(
        ok=True,
        latency_ms=saved.health.latency_ms,
        cleared=saved.cleared,
        warnings=list(saved.health.warnings),
        env_overrides=[
            EnvOverrideResponse(field=key, env_var=schema.field(key).env_var)
            for key in saved.env_overrides
        ],
    )


@router.delete(
    "/{name}/credentials",
    dependencies=[needs_scope("admin"), needs_person("disconnect a source")],
)
async def settings_disconnect_source(
    svc: Agg,
    name: str,
    purge_items: bool = False,
) -> DisconnectSourceResponse:
    """Remove a source's stored credentials; its cached items are kept unless purged."""
    schema = _editable_schema(svc, name)
    result = await source_service.disconnect_source(svc, schema, purge_items=purge_items)
    return DisconnectSourceResponse(
        ok=True,
        removed_fields=result.removed_fields,
        items_purged=result.items_purged,
        items_kept=result.items_kept,
        configured=svc.is_configured(name),
        env_overrides=[
            EnvOverrideResponse(field=key, env_var=schema.field(key).env_var)
            for key in result.env_fields
        ],
    )


def _editable_schema(svc: AggregatorService, name: str) -> CredentialSchema:
    require_source(svc, name, enabled=True)
    sources = dict(svc.iter_sources())
    if svc.credential_store.is_locked:
        raise ConfigError("Your source credentials are locked: set NOTESMCP_MASTER_KEY.")
    schema = source_service.credential_schema_for(name, sources[name])
    if schema is None:
        raise ValidationError(field="name", reason=f"no credential schema for {name}")
    return schema


def _fields_to_clear(
    schema: CredentialSchema, values: dict[str, str], clear: list[str]
) -> set[str]:
    keys = {f.key for f in schema.fields}
    for key in clear:
        # Named as a save names a field: the source's title for an unknown key, else the label.
        if key not in keys:
            raise ValidationError(field="clear", reason=f"{schema.title} has no field {key!r}")
        field = schema.field(key)
        if field.required:
            reason = f"{field.label} is required and cannot be cleared"
            raise ValidationError(field="clear", reason=reason)
        if (values.get(key) or "").strip():
            reason = f"{field.label} has a value and is also cleared"
            raise ValidationError(field="clear", reason=reason)
    return set(clear)


__all__ = ["router"]
