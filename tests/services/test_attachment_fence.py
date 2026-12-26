"""An attachment is read only by a caller who may read its item, even past an unfenced cache."""

from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from notesmcp.core.errors import NotFoundError
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import attachments
from tests.mcp_server._helpers import make_service

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


async def test_a_fenced_caller_reads_only_its_own_projects_files(tmp_path: Path) -> None:
    svc = await make_service()
    svc.settings.attachments_path = tmp_path / "files"
    acme = await svc.create_project("Acme")
    home = await svc.create_project("Home")
    item = await svc.add_item(title="plan", project_id=acme.id)
    saved = await attachments.store(
        svc, item.id, file_name="a.png", content_base64=base64.b64encode(PNG).decode(),
        added_by="test",
    )  # fmt: skip
    # Taken with no caller, so the cache is the shared one: only the item check is left to refuse.
    unfenced: Any = SimpleNamespace(cache=svc.cache, settings=svc.settings)

    async def read_as(project_id: str) -> bytes:
        fence = await ak.expand_fence(unfenced.cache, [(project_id, "read")])
        with acting_as(Actor(prefix="k", label="bot", scope="read", fence=fence)):
            return (await attachments.read(unfenced, saved["id"]))[1]

    assert await read_as(acme.id) == PNG
    with pytest.raises(NotFoundError):
        await read_as(home.id)
    await svc.cache.close()
