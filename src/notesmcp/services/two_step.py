"""Two-step sign-in in Settings: set it up with an authenticator app, check codes, turn it off."""

from __future__ import annotations

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ConfigError, ConflictError, ValidationError
from notesmcp.security.two_step import Setup, TwoStepState, TwoStepStore


def _store(agg: AggregatorService, master_key: str | None) -> TwoStepStore:
    if not master_key:
        raise ConfigError("The master key is not loaded, so sign-in codes cannot be read.")
    return TwoStepStore(agg.cache, master_key)


async def get_two_step(agg: AggregatorService, master_key: str | None) -> TwoStepState:
    return await _store(agg, master_key).state()


async def is_two_step_on(agg: AggregatorService, master_key: str | None) -> bool:
    return await _store(agg, master_key).is_on()


async def begin_two_step(agg: AggregatorService, master_key: str | None, account: str) -> Setup:
    store = _store(agg, master_key)
    if await store.is_on():
        raise ConflictError("sign-in codes are already on; turn them off to use another app")
    return await store.begin(account)


async def confirm_two_step(agg: AggregatorService, master_key: str | None, code: str) -> list[str]:
    """Turn sign-in codes on; the recovery codes are returned once and never again."""
    return await _store(agg, master_key).confirm(code)


async def check_sign_in_code(
    agg: AggregatorService, master_key: str | None, code: str, *, consume: bool = True
) -> bool:
    """Whether ``code`` passes (never while codes are off); a code that passes is used up.

    ``consume=False`` checks the code but never uses it up, for a caller that pairs it with another
    factor and must not spend a valid code when that other factor was wrong.
    """
    return await _store(agg, master_key).check(code, consume=consume)


async def turn_off_two_step(agg: AggregatorService, master_key: str | None, code: str) -> None:
    """Turn sign-in codes off; a current code proves the person still has the app."""
    store = _store(agg, master_key)
    if not await store.is_on():
        return
    if not await store.check(code):
        raise ValidationError(field="code", reason="that code does not match")
    await store.turn_off()


__all__ = [
    "begin_two_step",
    "check_sign_in_code",
    "confirm_two_step",
    "get_two_step",
    "is_two_step_on",
    "turn_off_two_step",
]
