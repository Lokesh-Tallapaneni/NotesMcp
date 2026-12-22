"""How the aggregator reports a source: one card per source, its state and traffic light."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, get_args

HealthLight = Literal["green", "amber", "red", "grey"]
# A source's state, decided once by ``SyncCollaborator.source_state``; the light is derived from it.
SourceState = Literal["ok", "stale", "failing", "never_synced", "not_configured"]
# Every state word ``SourceCard.state`` can report; pages are told the list so none is shown as ok.
SOURCE_STATES: tuple[str, ...] = get_args(SourceState)
_LIGHT: dict[str, HealthLight] = {
    "ok": "green",
    "stale": "amber",
    "failing": "red",
    "never_synced": "grey",
    "not_configured": "amber",
}


@dataclass(frozen=True, slots=True)
class SourceCard:
    name: str
    identity: str
    is_remote: bool
    items_total: int
    assigned_to_me: int
    last_sync_at: datetime | None
    last_sync_age_secs: int | None
    state: SourceState
    error: str | None
    unconfigured: bool = False
    warnings: tuple[str, ...] = ()
    # When the provider's rate limit frees up, from the source's own sync state.
    ratelimit_remaining: int | None = None
    ratelimit_resets_at: datetime | None = None
    next_retry_after: datetime | None = None

    @property
    def health(self) -> HealthLight:
        """The traffic light for this state (the agent briefing counts sources by it)."""
        return _LIGHT[self.state]


__all__ = ["SOURCE_STATES", "HealthLight", "SourceCard", "SourceState"]
