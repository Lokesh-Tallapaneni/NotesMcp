"""The one response shape for record routes: free-form, because the fields are the user's own."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class RecordPayload(BaseModel):
    """Record data and record-type descriptions; the keys depend on the user's record types."""

    model_config = ConfigDict(extra="allow")

    @classmethod
    def of(cls, data: dict[str, Any]) -> RecordPayload:
        return cls.model_validate(data)


__all__ = ["RecordPayload"]
