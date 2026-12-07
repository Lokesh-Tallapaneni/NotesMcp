"""Shared bases and field helpers for the wire models."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer


def _iso_offset(dt: datetime | None) -> str | None:
    """Emit ``datetime.isoformat()`` — preserves the ``+00:00`` UTC suffix.

    Pydantic's default JSON encoder normalizes UTC to ``Z``, changing the wire
    format the old ``serialize_*(dict)`` helpers produced. Callers depend on
    the ``+HH:MM`` form; every ``datetime`` field on a response model uses this
    serializer via the ``IsoDatetime`` / ``IsoDatetimeOpt`` aliases below.
    """
    return dt.isoformat() if dt is not None else None


IsoDatetime = Annotated[datetime, PlainSerializer(_iso_offset, when_used="json")]


IsoDatetimeOpt = Annotated[datetime | None, PlainSerializer(_iso_offset, when_used="json")]


def drop_generated_titles(schema: dict[str, Any]) -> None:
    """Remove pydantic's titles: they only repeat model and field names in every tool schema."""
    schema.pop("title", None)
    for prop in schema.get("properties", {}).values():
        if isinstance(prop, dict):
            prop.pop("title", None)


class WireModel(BaseModel):
    """Base of the typed answers: an unknown field is an error, never silently dropped."""

    model_config = ConfigDict(extra="forbid", json_schema_extra=drop_generated_titles)


class LooseModel(WireModel):
    """Like WireModel but tolerant of extra keys: record data carries the user's own fields."""

    model_config = ConfigDict(extra="allow")


def omit_none() -> Any:
    """A field that is left out of the answer when it is None."""
    return Field(default=None, exclude_if=lambda value: value is None)
