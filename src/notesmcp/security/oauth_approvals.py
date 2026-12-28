"""Apps waiting for the owner's Allow or Cancel, kept in memory between the page and its answer.

The page holds only a random id; what was asked stays here, so a page cannot change it. An answer
counts once, for a minute, in the same browser session and for the same request.
"""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass, field
from typing import Final

PAGE_SECONDS: Final = 600.0
ANSWER_SECONDS: Final = 60.0
_WAITING_MAX: Final = 200


@dataclass(slots=True)
class PendingApproval:
    """One request to connect, and the owner's answer once given."""

    session: str
    query: str
    client_id: str
    redirect_uri: str
    scopes: tuple[str, ...]
    expires: float
    answered: bool = False
    # The connection Allow made; None after Cancel.
    connection_id: str | None = None
    # Two presses of Allow at once wait here, so the second finds the first one's answer.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def may_write(self) -> bool:
        return "write" in self.scopes


class PendingApprovals:
    def __init__(self) -> None:
        self._waiting: dict[str, PendingApproval] = {}

    def open(
        self,
        *,
        session: str,
        query: str,
        client_id: str,
        redirect_uri: str,
        scopes: tuple[str, ...],
        now: float,
    ) -> str:
        """Remember a request a page is about to show; the id the page answers with."""
        live = [(t, w) for t, w in self._waiting.items() if w.expires > now]
        self._waiting = dict(live[-(_WAITING_MAX - 1) :])
        token = secrets.token_urlsafe(24)
        self._waiting[token] = PendingApproval(
            session, query, client_id, redirect_uri, scopes, now + PAGE_SECONDS
        )
        return token

    def get(self, token: str, *, session: str, now: float) -> PendingApproval | None:
        waiting = self._waiting.get(token)
        if waiting is None or waiting.expires <= now or waiting.session != session:
            return None
        return waiting

    def decide(self, waiting: PendingApproval, *, connection_id: str | None, now: float) -> None:
        """Record Allow (the connection made) or Cancel (None)."""
        waiting.answered = True
        waiting.connection_id = connection_id
        waiting.expires = now + ANSWER_SECONDS

    def take(self, token: str, *, session: str, query: str, now: float) -> PendingApproval | None:
        """The answer to exactly this request, once."""
        waiting = self.get(token, session=session, now=now)
        if waiting is None or not waiting.answered or waiting.query != query:
            return None
        del self._waiting[token]
        return waiting


__all__ = ["PendingApproval", "PendingApprovals"]
