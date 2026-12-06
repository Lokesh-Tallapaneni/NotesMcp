"""Record the ``[[wikilinks]]`` in a body: one written here, or one a sync created or changed."""

from __future__ import annotations

from notesmcp.hooks.contract import BodyChanged, HookContext, SyncFinished, on_body_changed, on_sync


def _bodies_changed(event: SyncFinished) -> list[str]:
    changes = event.changes
    edited = [i for i in changes.updated if "body" in changes.diffs.get(i, {})]
    return [*changes.created, *edited]


@on_sync(
    name="wikilinks",
    when=lambda e: e.outcome in {"ok", "partial"} and bool(_bodies_changed(e)),
    order=40,
    timeout_secs=30.0,
    default_enabled=True,
)
async def wikilinks(event: SyncFinished, ctx: HookContext) -> None:
    for row in await ctx.get_items(_bodies_changed(event)):
        await ctx.refresh_wikilinks(str(row["id"]), str(row["body"] or ""))


# Inline, so the links are stored when the write returns and a page that reads them next sees them.
@on_body_changed(name="wikilinks_on_write", order=40, timeout_secs=30.0, default_enabled=True)
async def wikilinks_on_write(event: BodyChanged, ctx: HookContext) -> None:
    await ctx.refresh_wikilinks(event.item_id, event.body)
