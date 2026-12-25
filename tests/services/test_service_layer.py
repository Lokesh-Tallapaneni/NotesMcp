"""The service layer: structure guards plus direct (no HTTP) tests of the extracted services."""

from __future__ import annotations

import ast
import base64
import importlib
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

import notesmcp.services as services_pkg
from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ConflictError, NotesMCPError, NotFoundError, ValidationError
from notesmcp.services import (
    agent_rules,
    attachments,
    changes,
    export,
    inbox,
    palette,
    pins,
    priorities,
    project_updates,
    saved_views,
    search,
    sources,
)
from tests.services._export import exported
from tests.web.conftest import _build_aggregator

SRC = Path(services_pkg.__file__).resolve().parent.parent
WEB_ROOT = SRC / "web"
# These modules hand the cache on by design: the websocket owns a long-lived connection and gives
# it to the wake registry, deps.py is the dependency provider, app.py wires the gates.
TRANSPORT_EXCEPTIONS = {"api/agents_ws.py", "deps.py", "app.py"}


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _item(agg: AggregatorService, title: str = "T") -> str:
    return str((await agg.add_item(title=title, is_task=True)).id)


# ---------------------------------------------------------------- structure guards


def _uses_cache(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        f"{path.name}:{n.lineno}"
        for n in ast.walk(tree)
        if isinstance(n, ast.Attribute) and n.attr == "cache"
    ]


def _web_modules() -> list[Path]:
    return list(WEB_ROOT.rglob("*.py"))


def _cache_offenders(root: Path) -> list[str]:
    """Cache uses under ``root``, labelled by path relative to it, outside the exempt modules."""
    offenders = []
    for f in sorted(root.rglob("*.py")):
        relative = f.relative_to(root).as_posix()
        if relative in TRANSPORT_EXCEPTIONS:
            continue
        offenders += [f"{relative}:{hit.rsplit(':', 1)[1]}" for hit in _uses_cache(f)]
    return offenders


def test_routes_and_pages_never_reach_into_the_cache() -> None:
    assert _cache_offenders(WEB_ROOT) == []


def test_the_web_layer_runs_no_sql_even_where_it_holds_the_cache() -> None:
    offenders = [
        f"{f.name}:{n.lineno}"
        for f in _web_modules()
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8")))
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "connect"
        and isinstance(n.func.value, ast.Attribute)
        and n.func.value.attr == "cache"
    ]
    assert offenders == []


def _imports(path: Path) -> set[str]:
    """The modules and names ``path`` imports, as ``module`` and ``module.name``."""
    found: set[str] = set()
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.ImportFrom) and n.module:
            found |= {n.module, *(f"{n.module}.{a.name}" for a in n.names)}
        elif isinstance(n, ast.Import):
            found |= {a.name for a in n.names}
    return found


def test_no_route_takes_the_raw_cache_or_the_messaging_module() -> None:
    """The agent routes took the cache through deps.get_cache_and_wake and called
    notesmcp.agents.messaging with it, out of this guard's sight (S3-01): they go through
    services that take ``agg``, as every other route does."""
    offenders = sorted(
        f"{f.relative_to(WEB_ROOT).as_posix()}: {name}"
        for f in _web_modules()
        if f.relative_to(WEB_ROOT).as_posix() not in TRANSPORT_EXCEPTIONS
        for name in _imports(f)
        if name.endswith(".get_cache_and_wake") or name.startswith("notesmcp.agents.messaging")
    )
    assert offenders == []


_AGENT_SERVICES = sorted(Path(services_pkg.__file__).parent.glob("agent*.py"))


@pytest.mark.parametrize("module", _AGENT_SERVICES, ids=lambda p: p.stem)
def test_agent_services_take_agg_then_wake_then_sup(module: Path) -> None:
    """One store and one order for every agent service: ``agg`` (never the bare cache, which
    skips the fenced reads that go through it), then ``wake``, then ``sup`` (S3-01)."""
    offenders = []
    for n in ast.parse(module.read_text(encoding="utf-8")).body:
        if not isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) or n.name.startswith("_"):
            continue
        names = [a.arg for a in n.args.args + n.args.kwonlyargs]
        if not set(names) & {"cache", "agg", "wake", "sup"}:
            continue  # pure helpers (titles, statuses) take no store
        expected = [x for x in ("agg", "wake", "sup") if x in names]
        if "cache" in names or names[: len(expected)] != expected:
            offenders.append(f"{n.name}{tuple(names)}")
    assert offenders == [], f"{module.name}: " + ", ".join(offenders)


def test_the_cache_class_is_only_imported_for_typing_outside_deps() -> None:
    offenders = []
    for f in _web_modules():
        if f.name == "deps.py":
            continue
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom) and any(a.name == "UnifiedCache" for a in n.names):
                offenders.append(f"{f.name}:{n.lineno}")
    assert offenders == []


def test_services_do_not_import_the_web_layer() -> None:
    offenders = []
    for f in (SRC / "services").glob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            module = n.module if isinstance(n, ast.ImportFrom) else None
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else []
            if (module or "").startswith("notesmcp.web") or any(
                x.startswith("notesmcp.web") for x in names
            ):
                offenders.append(f.name)
    assert offenders == []


def test_services_never_read_the_wall_clock_themselves() -> None:
    """Now comes from ``agg.clock``, or ``cache.agents.clock`` where only the cache is at hand."""
    offenders = []
    for f in (SRC / "services").glob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if (
                isinstance(n, ast.Attribute)
                and n.attr in {"now", "utcnow", "today", "time"}
                and isinstance(n.value, ast.Name)
                and n.value.id in {"datetime", "date", "time"}
            ) or (isinstance(n, ast.Name) and n.id == "utc_now"):
                offenders.append(f"{f.name}:{n.lineno}")
    assert offenders == []


def test_services_take_page_urls_from_core_paths() -> None:
    """A page path written out by hand in a service drifts when the page is renamed."""
    pattern = re.compile(r"""["']/(item|projects|search)[/?]""")
    offenders = [
        f"{f.name}:{n}"
        for f in (SRC / "services").glob("*.py")
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert offenders == []


def test_no_service_reaches_into_another_services_private_names() -> None:
    offenders = []
    for f in (SRC / "services").glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        aliases = {
            a.asname or a.name
            for n in ast.walk(tree)
            if isinstance(n, ast.ImportFrom) and n.module == "notesmcp.services"
            for a in n.names
        }
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("notesmcp.services."):
                offenders += [f"{f.name}: {a.name}" for a in n.names if a.name.startswith("_")]
            if (
                isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name)
                and n.value.id in aliases
                and n.attr.startswith("_")
            ):
                offenders.append(f"{f.name}: {n.value.id}.{n.attr}")
    assert offenders == []


def _imported_modules(path: Path) -> list[str]:
    found: list[str] = []
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.ImportFrom) and n.module:
            found.append(n.module)
        elif isinstance(n, ast.Import):
            found += [a.name for a in n.names]
    return found


def _web_importers(root: Path) -> list[str]:
    """Modules under ``root`` outside ``web/`` and the entry point that import the web layer."""
    return [
        f"{f.relative_to(root).as_posix()}:{module}"
        for f in sorted(root.rglob("*.py"))
        if f.relative_to(root).parts[0] != "web"
        and f.relative_to(root).as_posix() != "entrypoint.py"
        for module in _imported_modules(f)
        if module == "notesmcp.web" or module.startswith("notesmcp.web.")
    ]


def test_only_the_entry_point_imports_the_web_layer() -> None:
    assert _web_importers(SRC) == []


def test_the_web_import_guard_catches_a_violation(tmp_path: Path) -> None:
    (tmp_path / "operations").mkdir()
    (tmp_path / "operations" / "shape.py").write_text(
        "from notesmcp.web.schemas import ItemResponse\n", encoding="utf-8"
    )
    (tmp_path / "entrypoint.py").write_text("from notesmcp.web.app import create_app\n")
    assert _web_importers(tmp_path) == ["operations/shape.py:notesmcp.web.schemas"]


def _api_imports_of_pages(root: Path) -> list[str]:
    return [
        f"{f.name}:{module}"
        for f in sorted((root / "api").rglob("*.py"))
        for module in _imported_modules(f)
        if module.startswith("notesmcp.web.pages")
    ]


def test_api_routes_never_import_the_page_modules() -> None:
    assert _api_imports_of_pages(WEB_ROOT) == []


def test_the_page_import_guard_catches_a_violation(tmp_path: Path) -> None:
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "x.py").write_text(
        "def f():\n    from notesmcp.web.pages.settings.security import y\n", encoding="utf-8"
    )
    assert _api_imports_of_pages(tmp_path) == ["x.py:notesmcp.web.pages.settings.security"]


def test_the_cache_guard_catches_a_violation(tmp_path: Path) -> None:
    bad = tmp_path / "route.py"
    bad.write_text(
        "async def h(agg):\n    return await agg.cache.list_things()\n", encoding="utf-8"
    )
    assert _uses_cache(bad) == ["route.py:2"]


def test_only_the_named_transport_module_is_exempt_not_one_with_the_same_name(
    tmp_path: Path,
) -> None:
    uses_cache = "def h(agg):\n    return agg.cache\n"
    (tmp_path / "pages").mkdir()
    (tmp_path / "app.py").write_text(uses_cache, encoding="utf-8")
    (tmp_path / "pages" / "app.py").write_text(uses_cache, encoding="utf-8")
    assert _cache_offenders(tmp_path) == ["pages/app.py:2"]


# ---------------------------------------------------------------- project updates


async def test_project_updates_validate_and_store(agg: AggregatorService) -> None:
    project = await agg.create_project("Launch")
    pid = str(project.id)
    stored = await project_updates.post_update(
        agg, pid, body="  On schedule  ", health="on_track", author="web"
    )
    assert stored["body"] == "On schedule" and stored["health"] == "on_track"
    page = await project_updates.list_updates(agg, pid, 10)
    assert [u["body"] for u in page.window] == ["On schedule"] and page.next_cursor is None


@pytest.mark.parametrize(
    ("body", "health", "field"),
    [("   ", None, "body"), ("x" * 2001, None, "body"), ("ok", "great", "health")],
)
async def test_project_updates_reject_bad_input(
    agg: AggregatorService, body: str, health: str | None, field: str
) -> None:
    pid = str((await agg.create_project("P")).id)
    with pytest.raises(ValidationError) as err:
        await project_updates.post_update(agg, pid, body=body, health=health, author="web")
    assert field in str(err.value)
    page = await project_updates.list_updates(agg, pid, 10)
    assert (page.window, page.next_cursor) == ([], None)


async def test_project_updates_need_a_real_project(agg: AggregatorService) -> None:
    with pytest.raises(NotFoundError):
        await project_updates.list_updates(agg, "01JZZZZZZZZZZZZZZZZZZZZZZZ", 10)


async def test_project_target_reads_words_clears_and_rejects_nonsense(
    agg: AggregatorService,
) -> None:
    pid = str((await agg.create_project("P")).id)
    assert (await project_updates.set_target(agg, pid, "tomorrow")) is not None
    assert await project_updates.set_target(agg, pid, None) is None
    with pytest.raises(ValidationError):
        await project_updates.set_target(agg, pid, "  ")
    with pytest.raises(ValidationError):
        await project_updates.set_target(agg, pid, "the day after never")


# ---------------------------------------------------------------- agent rules


async def test_agent_rules_toggle_and_reject_unknown(agg: AggregatorService) -> None:
    listing = await agent_rules.rule_listing(agg)
    name = listing["rules"][0]["rule"]
    flipped = await agent_rules.set_rule(agg, name, not listing["rules"][0]["enabled"])
    assert flipped["rules"][0]["enabled"] is (not listing["rules"][0]["enabled"])
    with pytest.raises(NotFoundError):
        await agent_rules.set_rule(agg, "no-such-rule", True)


# ---------------------------------------------------------------- pins and priorities


async def test_pins_need_a_real_item_and_unpinning_is_harmless(agg: AggregatorService) -> None:
    item = await _item(agg)
    await pins.pin(agg, item)
    await pins.pin(agg, item)
    assert list(await pins.pinned_among(agg, [item])) == [item]
    await pins.unpin(agg, item)
    await pins.unpin(agg, item)
    assert await pins.pinned_among(agg, [item]) == {}
    with pytest.raises(NotFoundError):
        await pins.pin(agg, "01JZZZZZZZZZZZZZZZZZZZZZZZ")


async def test_priorities_set_clear_and_reject(agg: AggregatorService) -> None:
    item = await _item(agg)
    assert await priorities.set_priority(agg, item, "high") == "high"
    assert await agg.cache.get_priorities() == {item: "high"}
    assert await priorities.set_priority(agg, item, None) is None
    with pytest.raises(ValidationError):
        await priorities.set_priority(agg, item, "critical")
    with pytest.raises(NotFoundError):
        await priorities.set_priority(agg, "01JZZZZZZZZZZZZZZZZZZZZZZZ", "low")


# ---------------------------------------------------------------- saved views


async def test_saved_views_store_clean_state_and_refuse_duplicates(agg: AggregatorService) -> None:
    made = await saved_views.create_view(agg, "tasks", " Hot ", {"order": "priority", "mine": True})
    assert made["name"] == "Hot" and made["state"] == {"order": "priority", "mine": True}
    with pytest.raises(ConflictError):
        await saved_views.create_view(agg, "tasks", "hot", {})
    with pytest.raises(ValidationError):
        await saved_views.create_view(agg, "tasks", "Bad", {"tab": "nowhere"})
    with pytest.raises(ValidationError):
        await saved_views.create_view(agg, "tasks", "Junk", {"junk": "refused, not dropped"})
    with pytest.raises(ValidationError):
        await saved_views.create_view(agg, "tasks", "  ", {})
    await saved_views.delete_view(agg, made["id"])
    with pytest.raises(NotFoundError):
        await saved_views.delete_view(agg, made["id"])


# ---------------------------------------------------------------- attachments


@pytest.mark.parametrize(
    ("raw", "clean"),
    [("../../etc/passwd", "passwd"), ("a\\b\\c.txt", "c.txt"), ("x\x00y.png", "xy.png")],
)
def test_file_names_lose_directories_and_control_characters(raw: str, clean: str) -> None:
    assert attachments.clean_file_name(raw) == clean


@pytest.mark.parametrize("raw", ["", "  ", "..", "/"])
def test_empty_file_names_are_refused(raw: str) -> None:
    with pytest.raises(ValidationError):
        attachments.clean_file_name(raw)


def test_only_pdfs_and_known_images_get_a_real_type() -> None:
    assert attachments.detect_mime(b"%PDF-1.7") == "application/pdf"
    assert attachments.detect_mime(b"\x89PNG\r\n\x1a\nxxxx") == "image/png"
    assert attachments.detect_mime(b"<svg onload=alert(1)>") == "application/octet-stream"


async def test_attachments_store_read_and_remove(agg: AggregatorService, tmp_path: Path) -> None:
    agg.settings.attachments_path = tmp_path / "files"
    item = await _item(agg)
    data = b"%PDF-1.4 hello"
    view = await attachments.store(
        agg,
        item,
        file_name="a.pdf",
        content_base64=base64.b64encode(data).decode(),
        added_by="tester",
    )
    assert view["mime_type"] == "application/pdf" and view["added_by"] == "tester"
    row, body = await attachments.read(agg, view["id"])
    assert body == data and row["file_name"] == "a.pdf"
    await attachments.remove(agg, view["id"])
    with pytest.raises(NotFoundError):
        await attachments.read(agg, view["id"])


@pytest.mark.parametrize("payload", ["!!!not-base64!!!", ""])
async def test_attachments_reject_bad_content(
    agg: AggregatorService, tmp_path: Path, payload: str
) -> None:
    agg.settings.attachments_path = tmp_path / "files"
    item = await _item(agg)
    with pytest.raises(ValidationError):
        await attachments.store(agg, item, file_name="x.bin", content_base64=payload, added_by="t")
    assert await attachments.list_for_item(agg, item) == []


async def test_attachments_need_a_real_item(agg: AggregatorService, tmp_path: Path) -> None:
    agg.settings.attachments_path = tmp_path / "files"
    with pytest.raises(NotFoundError):
        await attachments.list_for_item(agg, "01JZZZZZZZZZZZZZZZZZZZZZZZ")


# ---------------------------------------------------------------- export, inbox, palette


async def test_export_omits_payloads_and_names_the_file(agg: AggregatorService) -> None:
    await _item(agg)
    payload = await exported(agg)
    assert all("raw_payload" not in row for row in payload["items"])
    assert export.export_filename(agg.local_day).startswith("notesmcp-export-")
    assert export.export_bytes(payload).startswith(b"{")


async def test_inbox_feed_checks_its_window_and_accept_all_is_zero_when_empty(
    agg: AggregatorService,
) -> None:
    await _item(agg)
    feed = await inbox.list_changes(agg, limit=10_000, days=365)
    assert isinstance(feed["items"], list) and feed["next_cursor"] is None
    with pytest.raises(ValidationError):
        await inbox.list_changes(agg, limit=10, days=10_000)
    assert await inbox.accept_all(agg) == []
    assert (await inbox.list_changes(agg, limit=10_000, review="pending"))["total"] == 0
    with pytest.raises(ValidationError):
        await inbox.list_changes(agg, limit=0, review="pending")


async def test_palette_routes_prefixes_and_dedupes(agg: AggregatorService) -> None:
    assert await palette.palette_entries(agg, "@") == []
    who = await palette.palette_entries(agg, "@sam")
    assert who[0]["kind"] == "person" and "assignee%3Asam" in who[0]["href"]
    commands = await palette.palette_entries(agg, ">sync")
    assert [c["action"] for c in commands] == ["sync-all"]
    await _item(agg, "Quarterly planning")
    found = await palette.palette_entries(agg, "Quarterly")
    assert any(e["kind"] in {"item", "note"} and e["label"] == "Quarterly planning" for e in found)
    everything = await palette.palette_entries(agg, "")
    keys = [(e["kind"], e["href"]) for e in everything]
    assert len(keys) == len(set(keys)) and len(everything) <= 30


# ---------------------------------------------------------------- sources, search, changes


async def test_health_report_is_ready_when_nothing_remote_is_configured(
    agg: AggregatorService,
) -> None:
    report = await sources.health_report(agg)
    assert report.status == "ready" and report.database == "ok" and report.sources == {}


async def test_fetching_an_azure_attachment_needs_the_azure_source(
    agg: AggregatorService,
) -> None:
    with pytest.raises(NotesMCPError, match="azure"):
        await sources.fetch_attachment(agg, "azure", "00000000-0000-0000-0000-000000000000")


@pytest.mark.parametrize(
    ("value", "is_uuid"),
    [("00000000-0000-0000-0000-000000000000", True), ("nope", False), ("../x", False), ("", False)],
)
def test_azure_attachment_ids_must_be_uuids(value: str, is_uuid: bool) -> None:
    from notesmcp.sources.azure.source import AzureSource

    assert (AzureSource.check_attachment_id(value) is None) is is_uuid


async def test_did_you_mean_needs_exactly_one_misspelled_word(agg: AggregatorService) -> None:
    await _item(agg, "Quarterly planning")
    assert await search.did_you_mean(agg, "two words here", None) == (None, None)
    assert await search.did_you_mean(agg, "tag:foo", None) == (None, None)
    suggestion, count = await search.did_you_mean(agg, "quartrly", None)
    assert suggestion == "quarterly" and count == 1


async def test_latest_changes_names_who_changed_an_item(agg: AggregatorService) -> None:
    item = await _item(agg)
    assert await changes.latest_changes(agg, []) == {}
    latest = await changes.latest_changes(agg, [item])
    assert item in latest and latest[item]["op"]


@pytest.mark.parametrize(
    ("shape", "model"),
    [
        ("services.today:PlannedRow", "web.schemas.today:PlannedTaskRowResponse"),
        ("services.today:HoldingUp", "web.schemas.today:HoldingUpResponse"),
        ("services.today:ProjectTally", "web.schemas.today:ProjectTallyResponse"),
        ("services.today:RecentEntry", "web.schemas.today:RecentEntryResponse"),
        ("services.today:SnoozeReturn", "web.schemas.today:BackFromSnoozeResponse"),
        ("services.today:PinnedNote", "web.schemas.today:PinnedNoteResponse"),
        ("services.today:PlanView", "web.schemas.tasks:PlanResponse"),
        ("services.inbox:ChangeEntry", "web.schemas.inbox:ChangeResponse"),
        ("services.inbox:ChangePreview", "web.schemas.inbox:ChangePreviewResponse"),
        ("services.palette:PaletteEntry", "web.schemas.nav:PaletteEntryResponse"),
    ],
)
def test_a_service_shape_names_the_same_fields_as_its_route_model(shape: str, model: str) -> None:
    """A field added on one side only would otherwise surface first at the route or on Android."""

    def load(ref: str) -> Any:
        module, name = ref.split(":")
        return getattr(importlib.import_module(f"notesmcp.{module}"), name)

    typed = load(shape)
    assert typed.__required_keys__ | typed.__optional_keys__ == set(load(model).model_fields)
