"""Two-step sign-in: the password, then a code from an authenticator app or a recovery code.

The secret is kept encrypted with the master key; recovery codes only as hashes, each good once.
A code is good once too: the step it belongs to is remembered, so a code seen over a shoulder
cannot sign in again within its 30 seconds.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from notesmcp.core.errors import ValidationError
from notesmcp.credentials.crypto import decrypt, encrypt
from notesmcp.security import totp

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

_SECRET = "two_step_secret"
_PENDING = "two_step_pending"
_RECOVERY = "two_step_recovery"
_LAST_STEP = "two_step_last_step"
RECOVERY_CODES = 10
_RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no 0/o, 1/l/i to misread


@dataclass(slots=True, frozen=True)
class TwoStepState:
    on: bool
    recovery_left: int


@dataclass(slots=True, frozen=True)
class Setup:
    """What the person scans (``uri``) or types (``secret``) into an authenticator app."""

    secret: str
    uri: str


def _recovery_code() -> str:
    letters = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(10))
    return f"{letters[:5]}-{letters[5:]}"


def _digest(code: str) -> str:
    return hashlib.sha256("".join(code.lower().split()).encode("utf-8")).hexdigest()


class TwoStepStore:
    """Reads and changes the two-step settings kept in ``app_settings``."""

    def __init__(self, cache: UnifiedCache, master_key: str) -> None:
        self._cache = cache
        self._master_key = master_key

    async def state(self) -> TwoStepState:
        on = await self._cache.get_app_setting(_SECRET) is not None
        return TwoStepState(on=on, recovery_left=len(await self._recovery()) if on else 0)

    async def is_on(self) -> bool:
        return await self._cache.get_app_setting(_SECRET) is not None

    async def begin(self, account: str) -> Setup:
        """A new secret, kept aside until a code from it confirms the app has it."""
        secret = totp.new_secret()
        await self._cache.set_app_setting(_PENDING, self._seal(secret))
        return Setup(secret=secret, uri=totp.setup_uri(secret, account=account))

    async def confirm(self, code: str, *, now: float | None = None) -> list[str]:
        """Turn two-step on with the pending secret; returns the recovery codes, shown once."""
        sealed = await self._cache.get_app_setting(_PENDING)
        if sealed is None:
            raise ValidationError(field="code", reason="start the setup again: no app is waiting")
        secret = self._open(sealed)
        step = totp.matching_step(secret, code, time.time() if now is None else now)
        if step is None:
            raise ValidationError(field="code", reason="that code does not match; try the next one")
        codes = [_recovery_code() for _ in range(RECOVERY_CODES)]
        async with self._cache.transaction():
            await self._cache.set_app_setting(_SECRET, sealed)
            await self._cache.set_app_setting(_LAST_STEP, str(step))
            await self._cache.set_app_setting(_RECOVERY, json.dumps([_digest(c) for c in codes]))
            await self._cache.delete_app_setting(_PENDING)
        return codes

    async def check(self, code: str, *, now: float | None = None, consume: bool = True) -> bool:
        """Whether ``code`` (an app code or an unused recovery code) passes; it is used up.

        With codes off no code passes: a caller that asked for one must not get in without it.
        ``consume=False`` verifies the code but never uses it up: a caller pairing it with another
        factor can do the same work (so timing cannot tell the factors apart) without spending a
        valid code when the other factor was wrong.
        """
        sealed = await self._cache.get_app_setting(_SECRET)
        if sealed is None:
            return False
        seen = await self._cache.get_app_setting_row(_LAST_STEP)
        last = int(seen[0]) if seen is not None else -1
        step = totp.matching_step(
            self._open(sealed), code, time.time() if now is None else now, after=last
        )
        if step is not None:
            if not consume:
                return True
            # Compare-and-set: of two sign-ins racing with one code, only the first passes.
            return await self._cache.set_app_setting_if_unchanged(
                _LAST_STEP, str(step), expected=seen
            )
        found = await self._cache.get_app_setting_row(_RECOVERY)
        left = [str(d) for d in json.loads(found[0])] if found is not None else []
        digest = _digest(code)
        if not any(secrets.compare_digest(digest, kept) for kept in left):
            return False
        if not consume:
            return True
        return await self._cache.set_app_setting_if_unchanged(
            _RECOVERY, json.dumps([kept for kept in left if kept != digest]), expected=found
        )

    async def turn_off(self) -> None:
        async with self._cache.transaction():
            for key in (_SECRET, _PENDING, _RECOVERY, _LAST_STEP):
                await self._cache.delete_app_setting(key)

    async def _recovery(self) -> list[str]:
        raw = await self._cache.get_app_setting(_RECOVERY)
        return [str(d) for d in json.loads(raw)] if raw else []

    def _seal(self, secret: str) -> str:
        return base64.b64encode(encrypt(secret, master_key=self._master_key)).decode("ascii")

    def _open(self, sealed: str) -> str:
        return decrypt(base64.b64decode(sealed), master_key=self._master_key)


@dataclass(slots=True, frozen=True)
class WaitingSignIn:
    remember: bool
    next_path: str
    expires: float
    # The session epoch the password was checked in; a password change since ends the sign-in.
    epoch: int
    tries: int = 0


PENDING_SECONDS = 300.0
MAX_CODE_TRIES = 5


class PendingSignIns:
    """Sign-ins whose password passed and that wait for their code, by a random token.

    Each waits five minutes and allows five codes; the password must be typed again after that.
    """

    def __init__(self) -> None:
        self._waiting: dict[str, WaitingSignIn] = {}

    def add(self, *, remember: bool, next_path: str, now: float, epoch: int) -> str:
        self._waiting = {t: w for t, w in self._waiting.items() if w.expires > now}
        token = secrets.token_urlsafe(24)
        self._waiting[token] = WaitingSignIn(remember, next_path, now + PENDING_SECONDS, epoch)
        return token

    def get(self, token: str, now: float) -> WaitingSignIn | None:
        waiting = self._waiting.get(token)
        if waiting is None or waiting.expires <= now:
            self._waiting.pop(token, None)
            return None
        return waiting

    def failed(self, token: str) -> bool:
        """Count a wrong code; whether this sign-in may still try."""
        waiting = self._waiting.get(token)
        if waiting is None:
            return False
        if waiting.tries + 1 >= MAX_CODE_TRIES:
            del self._waiting[token]
            return False
        self._waiting[token] = replace(waiting, tries=waiting.tries + 1)
        return True

    def finish(self, token: str) -> None:
        self._waiting.pop(token, None)


async def turn_off_two_step(cache: UnifiedCache) -> None:
    """Without the master key: the command-line reset that lets the master key sign in again."""
    async with cache.transaction():
        for key in (_SECRET, _PENDING, _RECOVERY, _LAST_STEP):
            await cache.delete_app_setting(key)


__all__ = [
    "RECOVERY_CODES",
    "PendingSignIns",
    "Setup",
    "TwoStepState",
    "TwoStepStore",
    "WaitingSignIn",
    "turn_off_two_step",
]
