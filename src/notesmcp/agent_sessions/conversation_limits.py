"""How many conversations one agent runs at once and how long an idle one keeps its process.

Both are server settings the person changes from the web or the phone; workers read them on
each pass, so a change applies at once. Lowering the limit never stops a running turn.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from notesmcp.core.errors import ValidationError

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

IDLE_KEY: Final = "agent_conversation_idle_minutes"
AT_ONCE_KEY: Final = "agent_conversations_at_once"
DEFAULT_IDLE_MINUTES: Final = 15
DEFAULT_AT_ONCE: Final = 3
IDLE_RANGE: Final = (1, 1440)
AT_ONCE_RANGE: Final = (1, 10)


@dataclass(frozen=True, slots=True)
class ConversationLimits:
    idle_minutes: int
    at_once: int

    @property
    def idle_s(self) -> float:
        return self.idle_minutes * 60.0


async def read_limits(cache: UnifiedCache) -> ConversationLimits:
    return ConversationLimits(
        idle_minutes=_stored(
            await cache.get_app_setting(IDLE_KEY), DEFAULT_IDLE_MINUTES, IDLE_RANGE
        ),
        at_once=_stored(await cache.get_app_setting(AT_ONCE_KEY), DEFAULT_AT_ONCE, AT_ONCE_RANGE),
    )


async def save_limits(
    cache: UnifiedCache, *, idle_minutes: int | None, at_once: int | None
) -> ConversationLimits:
    """Store the given values (each checked against its range) and answer both."""
    if idle_minutes is not None:
        _check("idle_minutes", idle_minutes, IDLE_RANGE)
    if at_once is not None:
        _check("at_once", at_once, AT_ONCE_RANGE)
    async with cache.transaction():
        if idle_minutes is not None:
            await cache.set_app_setting(IDLE_KEY, str(idle_minutes))
        if at_once is not None:
            await cache.set_app_setting(AT_ONCE_KEY, str(at_once))
    return await read_limits(cache)


def _check(field: str, value: int, bounds: tuple[int, int]) -> None:
    low, high = bounds
    # bool is an int: true would read as 1.
    if isinstance(value, bool) or not low <= value <= high:
        raise ValidationError(field=field, reason=f"must be from {low} to {high}")


def _stored(raw: str | None, default: int, bounds: tuple[int, int]) -> int:
    """The stored number, or the default when unset or out of range (never a crash)."""
    try:
        value = int(raw) if raw is not None else default
    except ValueError:
        return default
    low, high = bounds
    return value if low <= value <= high else default
