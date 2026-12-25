"""Automations: the four MCP tools agents draft with, and the routes the Settings page uses.

The tools (``automation_catalog``, ``find_automations``, ``write_automation``,
``try_automation``) let any connected AI design an automation from a sentence; what an agent
saves is a draft. Turning one on, the run history, channels and their secrets, and "describe it"
are HTTP routes for a person's admin key.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

from veloce import APIRouter, Body, Request

from notesmcp.core.automation_events import TRIGGERS, fields_for
from notesmcp.core.errors import ValidationError
from notesmcp.services import automation_channels as channels
from notesmcp.services import automations as service
from notesmcp.services.automations import AutomationView, Rendered
from notesmcp.services.pagination import clip_limit, paged_window, query_fingerprint
from notesmcp.web import state as app_state
from notesmcp.web.api._responses import answer_created
from notesmcp.web.deps import (
    Agg,
    Flag,
    RequiredFlag,
    get_event_publisher,
    get_identity,
    get_wake,
    needs_person,
    needs_scope,
    read_flag,
)
from notesmcp.web.schemas import (
    AutomationCatalogResponse,
    AutomationChannelResponse,
    AutomationChannelSavedResponse,
    AutomationChannelsResponse,
    AutomationChannelTestResponse,
    AutomationDescribeResponse,
    AutomationRenderedResponse,
    AutomationResponse,
    AutomationRunResponse,
    AutomationRunsResponse,
    AutomationsResponse,
    AutomationTryResponse,
)

router = APIRouter(prefix="/automations", tags=["automations"])
_PERSON = needs_person("manage automations")

_CONDITIONS = {
    "projects": "project ids; their sub-projects count too",
    "tags_any": "tag names; the item has at least one",
    "tags_all": "tag names; the item has every one",
    "who": 'who made the change: any of "person", "agent", "source", "system"',
    "sources": "source names: local, github, notion, todoist…",
    "kind": '"task" or "note"',
    "assignee": '"set", "none" or "me"',
    "changed_fields": "for item.updated: any of title, body, due_at, project_id, done…",
    "expression": "a Jinja expression over the same fields, true to send",
}
_FILTERS = {
    "date(fmt)": "a time in the server's zone, strftime format (default: Fri 25 Dec 15:32)",
    "ago": "a time as '3 hours ago' or 'in 2 days'",
    "markdown_to_text": "Markdown as plain text (links as their text)",
    "escape_html": "text safe inside HTML (Telegram parse_mode HTML)",
    "escape_markdown": "text safe inside Telegram MarkdownV2",
    "tojson": "a value as JSON, the way to put text in a JSON body",
    "truncate(n)": "cut to n characters",
}


def _automation(view: AutomationView) -> AutomationResponse:
    return AutomationResponse(**{**asdict(view), "events": list(view.events)})


def _rendered(r: Rendered) -> AutomationRenderedResponse:
    return AutomationRenderedResponse(**asdict(r))


def _channel(view: channels.ChannelView) -> AutomationChannelResponse:
    return AutomationChannelResponse(**{**asdict(view), "secrets": list(view.secrets)})


@router.get(
    "/catalog",
    dependencies=[needs_scope("read")],
    expose_as_mcp_tool=True,
    summary="Automation catalog",
    mcp_description=(
        "Start here to draft an automation (when an event happens, send a message): the "
        "triggers with the fields a message template can use ({{ item.title }}…), the "
        "conditions, the channels a message can go to (by id), the presets and the filters. "
        "Templates are Jinja."
    ),
)
async def automation_catalog(agg: Agg) -> AutomationCatalogResponse:
    triggers = [
        {**asdict(t), "fields": [asdict(f) for f in fields_for([t.name])]} for t in TRIGGERS
    ]
    return AutomationCatalogResponse.model_validate(
        {
            "triggers": triggers,
            "conditions": _CONDITIONS,
            "channels": await channels.channel_names(agg),
            "presets": channels.presets(),
            "filters": _FILTERS,
        }
    )


@router.get(
    "",
    dependencies=[needs_scope("read")],
    expose_as_mcp_tool=True,
    summary="Find automations",
    mcp_description=(
        "Every automation (pass next_cursor as cursor for more), or one by automation_id, with "
        "its message and conditions."
    ),
)
async def find_automations(
    agg: Agg, automation_id: str | None = None, limit: int = 20, cursor: str | None = None
) -> AutomationsResponse:
    views = (
        [await service.get_automation(agg, automation_id)]
        if automation_id
        else await service.list_automations(agg)
    )
    size = clip_limit(limit, service.MAX_AUTOMATIONS)
    page = paged_window(views, cursor, size, query_fingerprint("automations", automation_id))
    return AutomationsResponse(
        items=[_automation(v) for v in page.window],
        next_cursor=page.next_cursor,
        limit=page.limit,
        total=page.total,
    )


@router.post(
    "",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Write automation",
    mcp_description=(
        "Create an automation, or replace one by automation_id. events: trigger names; "
        "conditions: see automation_catalog; message: a Jinja template; channel_id: one of the "
        "catalog's channels. An agent saves a draft (enabled false): the person reviews it and "
        "turns it on. Run try_automation first."
    ),
)
async def write_automation(
    agg: Agg,
    name: Annotated[str, Body(embed=True)],
    events: Annotated[list[str], Body(embed=True)],
    message: Annotated[str, Body(embed=True)],
    channel_id: Annotated[str, Body(embed=True)],
    conditions: Annotated[dict[str, Any] | None, Body(None, embed=True)] = None,
    per_minute: Annotated[int, Body(20, embed=True)] = 20,
    automation_id: Annotated[str | None, Body(None, embed=True)] = None,
    enabled: Annotated[Flag, Body(False, embed=True)] = False,
) -> AutomationResponse:
    view = await service.save_automation(
        agg,
        automation_id=automation_id,
        name=name,
        events=events,
        conditions=conditions or {},
        message=message,
        channel_id=channel_id,
        per_minute=per_minute,
        enabled=read_flag(enabled, "enabled", False),
    )
    if automation_id is None:
        answer_created()
    return _automation(view)


@router.post(
    "/try",
    dependencies=[needs_scope("read")],
    expose_as_mcp_tool=True,
    summary="Try automation",
    mcp_description=(
        "Render an automation without sending anything. mode preview: the message and request "
        "for the newest matching event of the week. mode backtest: how often it would have "
        "fired over the last days (1-30) and the newest messages it would have sent. Give "
        "automation_id, or events, conditions, message and channel_id for one not saved yet."
    ),
)
async def try_automation(
    agg: Agg,
    mode: Annotated[str, Body(embed=True)],
    automation_id: Annotated[str | None, Body(None, embed=True)] = None,
    events: Annotated[list[str] | None, Body(None, embed=True)] = None,
    conditions: Annotated[dict[str, Any] | None, Body(None, embed=True)] = None,
    message: Annotated[str | None, Body(None, embed=True)] = None,
    channel_id: Annotated[str | None, Body(None, embed=True)] = None,
    days: Annotated[int, Body(7, embed=True)] = 7,
) -> AutomationTryResponse:
    if mode not in {"preview", "backtest"}:
        raise ValidationError(field="mode", reason='"preview" or "backtest"')
    if automation_id:
        draft = await service.draft_of(agg, automation_id)
    else:
        if not (events and message and channel_id):
            raise ValidationError(
                field="automation_id",
                reason="give automation_id, or events, message and channel_id",
            )
        draft = await service.checked_draft(
            agg, events=events, conditions=conditions or {}, message=message, channel_id=channel_id
        )
    if mode == "preview":
        rendered, real = await service.preview(agg, draft)
        return AutomationTryResponse(mode=mode, real_event=real, preview=_rendered(rendered))
    result = await service.backtest(agg, draft, days=days)
    return AutomationTryResponse(
        mode=mode,
        days=result.days,
        changes_read=result.changes_read,
        capped=result.capped,
        matched=result.matched,
        per_day=result.per_day,
        samples=[_rendered(s) for s in result.samples],
        note="Items are shown as they are now, not as they were when each change happened.",
    )


@router.patch("/{automation_id}", dependencies=[needs_scope("admin"), _PERSON])
async def automation_set_enabled(
    agg: Agg, automation_id: str, enabled: Annotated[RequiredFlag, Body(embed=True)]
) -> AutomationResponse:
    """Turn an automation on (it sends what happens from now on) or off."""
    return _automation(await service.set_enabled(agg, automation_id, enabled))


@router.delete("/{automation_id}", dependencies=[needs_scope("write")], status_code=204)
async def automation_delete(agg: Agg, automation_id: str) -> None:
    """Remove an automation and its history (an agent: only a draft)."""
    await service.delete_automation(agg, automation_id)


@router.get("/{automation_id}/runs", dependencies=[needs_scope("admin"), _PERSON])
async def automation_runs(agg: Agg, automation_id: str) -> AutomationRunsResponse:
    """The automation's last 50 runs, newest first."""
    runs = await service.list_runs(agg, automation_id)
    return AutomationRunsResponse(
        next_cursor=None,
        limit=service.MAX_RUNS_SHOWN,
        items=[
            AutomationRunResponse(
                id=r.id,
                delivery_id=r.delivery_id,
                event=r.event,
                item_id=r.item_id,
                status=r.status,
                attempts=r.attempt,
                status_code=r.response_code,
                failure=r.failure,
                response_excerpt=r.response_excerpt,
                duration_ms=r.duration_ms,
                queued_at=r.queued_at,
                at=r.at,
            )
            for r in runs
        ],
    )


@router.post("/describe", dependencies=[needs_scope("admin"), _PERSON])
async def automation_describe(
    request: Request,
    agg: Agg,
    agent_id: Annotated[str, Body(embed=True)],
    text: Annotated[str, Body(embed=True)],
) -> AutomationDescribeResponse:
    """Ask one of your agents to draft an automation from a sentence; it answers in its chat."""
    chat_id, name = await service.describe(
        agg,
        get_wake(request),
        app_state.agent_supervisor(request.app),
        owner_prefix=get_identity(request),
        agent_id=agent_id,
        text=text,
        publish_event=get_event_publisher(request),
    )
    return AutomationDescribeResponse(chat_id=chat_id, agent_name=name)


# Channels ---------------------------------------------------------------------------------------


@router.get("/channels", dependencies=[needs_scope("admin"), _PERSON])
async def automation_channels_list(agg: Agg) -> AutomationChannelsResponse:
    """Every channel (secrets by name only), with the presets a new one can start from."""
    views = await channels.list_channels(agg)
    return AutomationChannelsResponse.model_validate(
        {
            "items": [_channel(v).model_dump() for v in views],
            "next_cursor": None,
            "limit": channels.MAX_CHANNELS,
            "total": len(views),
            "presets": channels.presets(),
            "allow_private": agg.settings.webhooks_allow_private,
        }
    )


async def _save(
    agg: Agg, channel_id: str | None, name: str, preset: str, method: str | None, url: str | None,
    headers: dict[str, Any] | None, content_type: str | None, body: str | None, sign: Flag,
    secrets: dict[str, str | None] | None,
) -> AutomationChannelSavedResponse:  # fmt: skip
    view, signing = await channels.save_channel(
        agg,
        channel_id=channel_id,
        name=name,
        preset=preset,
        method=method,
        url=url,
        headers=headers,
        content_type=content_type,
        body=body,
        sign=read_flag(sign, "sign", False),
        secret_values_given=secrets,
    )
    return AutomationChannelSavedResponse(channel=_channel(view), signing_secret=signing)


@router.post("/channels", dependencies=[needs_scope("admin"), _PERSON])
async def automation_channels_create(
    agg: Agg,
    name: Annotated[str, Body(embed=True)],
    preset: Annotated[str, Body(embed=True)],
    method: Annotated[str | None, Body(None, embed=True)] = None,
    url: Annotated[str | None, Body(None, embed=True)] = None,
    headers: Annotated[dict[str, Any] | None, Body(None, embed=True)] = None,
    content_type: Annotated[str | None, Body(None, embed=True)] = None,
    body: Annotated[str | None, Body(None, embed=True)] = None,
    sign: Annotated[Flag, Body(False, embed=True)] = False,
    secrets: Annotated[dict[str, str | None] | None, Body(None, embed=True)] = None,
) -> AutomationChannelSavedResponse:
    """Add a channel from a preset; parts not given come from the preset."""
    saved = await _save(agg, None, name, preset, method, url, headers, content_type, body, sign,
                        secrets)  # fmt: skip
    answer_created()
    return saved


@router.put("/channels/{channel_id}", dependencies=[needs_scope("admin"), _PERSON])
async def automation_channels_update(
    agg: Agg,
    channel_id: str,
    name: Annotated[str, Body(embed=True)],
    preset: Annotated[str, Body(embed=True)],
    method: Annotated[str | None, Body(None, embed=True)] = None,
    url: Annotated[str | None, Body(None, embed=True)] = None,
    headers: Annotated[dict[str, Any] | None, Body(None, embed=True)] = None,
    content_type: Annotated[str | None, Body(None, embed=True)] = None,
    body: Annotated[str | None, Body(None, embed=True)] = None,
    sign: Annotated[Flag, Body(False, embed=True)] = False,
    secrets: Annotated[dict[str, str | None] | None, Body(None, embed=True)] = None,
) -> AutomationChannelSavedResponse:
    """Replace a channel; a secret not named keeps its value, null removes it."""
    return await _save(agg, channel_id, name, preset, method, url, headers, content_type, body,
                       sign, secrets)  # fmt: skip


@router.patch("/channels/{channel_id}", dependencies=[needs_scope("admin"), _PERSON])
async def automation_channels_set_enabled(
    agg: Agg, channel_id: str, enabled: Annotated[RequiredFlag, Body(embed=True)]
) -> AutomationChannelResponse:
    """Turn a channel back on after failures (its waiting runs go now) or off."""
    return _channel(await channels.set_channel_enabled(agg, channel_id, enabled))


@router.delete(
    "/channels/{channel_id}", dependencies=[needs_scope("admin"), _PERSON], status_code=204
)
async def automation_channels_delete(agg: Agg, channel_id: str) -> None:
    """Remove a channel, its secrets and the automations that send to it."""
    await channels.delete_channel(agg, channel_id)


@router.post("/channels/{channel_id}/test", dependencies=[needs_scope("admin"), _PERSON])
async def automation_channels_test(agg: Agg, channel_id: str) -> AutomationChannelTestResponse:
    """Send a sample message through the channel now and say how the receiver answered."""
    result = await channels.test_channel(agg, channel_id)
    return AutomationChannelTestResponse(
        ok=result.failure is None,
        status_code=result.code,
        failure=result.failure,
        response_excerpt=result.excerpt,
        duration_ms=result.duration_ms,
    )


__all__ = ["router"]
