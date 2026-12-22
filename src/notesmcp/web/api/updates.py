"""App updates and uninstall for a packaged build (HTTP only, never MCP tools).

The desktop app and ``--serve`` set ``agg.updates``; from source it is None and only the status
answers, with ``packaged: false``. The desktop app adds ``desktop_uninstall`` to the app state.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import Annotated, Final

from veloce import APIRouter, Body, Request

from notesmcp import __version__
from notesmcp.core.errors import ConflictError, NotFoundError
from notesmcp.core.updates import UpdateChannel, UpdateStatus
from notesmcp.desktop.uninstall import cleaned_folders
from notesmcp.services import uninstall as uninstall_service
from notesmcp.web.deps import (
    Agg,
    Flag,
    is_local_caller,
    needs_person,
    needs_scope,
    read_flag,
    require_local,
)
from notesmcp.web.schemas import UpdateStatusResponse

router = APIRouter(prefix="/settings", tags=["settings"])
_INSTALL_DELAY_SECS: Final[float] = 0.3  # the answer reaches the page before the app exits


def _uninstaller(request: Request) -> Callable[[bool], None] | None:
    found: Callable[[bool], None] | None = request.app.state.get("desktop_uninstall")
    return found


def _answer(updates: UpdateChannel | None, request: Request) -> UpdateStatusResponse:
    status = updates.status() if updates is not None else UpdateStatus(current=__version__)
    return UpdateStatusResponse(
        packaged=updates is not None,
        current=status.current,
        version=status.version,
        downloaded=status.downloaded,
        refused=status.refused,
        error=status.error,
        checked_at=status.checked_at.isoformat() if status.checked_at else None,
        can_uninstall=_uninstaller(request) is not None,
        can_delete_data=_uninstaller(request) is not None and is_local_caller(request),
    )


def _channel(agg: Agg) -> UpdateChannel:
    if agg.updates is None:
        raise ConflictError(
            "updates come with the installed app; this copy is updated by reinstalling it",
            details={"reason": "not_packaged"},
        )
    return agg.updates


@router.get("/update", dependencies=[needs_scope("read")])
async def settings_update(request: Request, agg: Agg) -> UpdateStatusResponse:
    """The running version and the last update check."""
    return _answer(agg.updates, request)


@router.post(
    "/update/check",
    dependencies=[needs_scope("admin"), needs_person("check for updates")],
)
async def settings_update_check(request: Request, agg: Agg) -> UpdateStatusResponse:
    """Check for an update now and download it; a download that fails its check is refused."""
    await _channel(agg).check()
    return _answer(agg.updates, request)


@router.post(
    "/update/install",
    status_code=202,
    dependencies=[needs_scope("admin"), needs_person("install an update")],
)
async def settings_update_install(request: Request, agg: Agg) -> None:
    """Install the verified update; NotesMCP closes and the installer starts the new version."""
    channel = _channel(agg)
    if not channel.status().downloaded:
        raise ConflictError("no verified update to install", details={"reason": "no_update"})
    tasks: set[asyncio.Task[None]] = request.app.state.bg_tasks

    def install() -> None:
        task = asyncio.ensure_future(channel.apply())
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    asyncio.get_running_loop().call_later(_INSTALL_DELAY_SECS, install)


@router.post(
    "/uninstall",
    status_code=202,
    dependencies=[needs_scope("admin"), needs_person("uninstall NotesMCP")],
)
async def settings_uninstall(
    request: Request,
    agg: Agg,
    delete_data: Annotated[Flag, Body(embed=True)] = False,
    confirm: Annotated[int | None, Body(None, embed=True)] = None,
) -> None:
    """Uninstall the desktop app; deleting the data needs the local item count as ``confirm``.

    Deleting the data is only for a person at this computer: a phone key cannot erase it.
    """
    delete_data = read_flag(delete_data, "delete_data", default=False)
    if delete_data:
        require_local(request, "delete NotesMCP's data")
    uninstall = _uninstaller(request)
    if uninstall is None:
        raise NotFoundError("uninstalling from Settings is part of the NotesMCP desktop app")
    folders = [str(folder) for folder in cleaned_folders(agg.settings)]
    await uninstall_service.check_uninstall(
        agg, delete_data=delete_data, confirm=confirm, folders=folders
    )
    # The app stops this server first, so it runs off the event loop, after the answer is sent.
    threading.Timer(_INSTALL_DELAY_SECS, uninstall, args=(delete_data,)).start()
