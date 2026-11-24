"""The old API keys page now lives in the Settings shell (``/settings?tab=keys``)."""

from __future__ import annotations

from typing import Any

from veloce import APIRouter, RedirectResponse, Request

router = APIRouter(tags=["settings", "api-keys"])


@router.get("/settings/security/api-keys")
async def api_keys_get(request: Request) -> Any:
    return RedirectResponse(url="/settings?tab=keys", status_code=303)
