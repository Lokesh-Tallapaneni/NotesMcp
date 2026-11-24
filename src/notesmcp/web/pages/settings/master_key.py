"""The old Master key page now lives in the Settings shell (``/settings?tab=master``)."""

from __future__ import annotations

from typing import Any

from veloce import APIRouter, RedirectResponse, Request

router = APIRouter(tags=["settings", "master-key"])


@router.get("/settings/security/master-key")
async def master_key_get(request: Request) -> Any:
    return RedirectResponse(url="/settings?tab=master", status_code=303)
