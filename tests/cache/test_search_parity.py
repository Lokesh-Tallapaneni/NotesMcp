"""Search finds the same items on SQLite and on Postgres, exact matches first, with highlights.

The two engines rank differently (bm25 against ts_rank), so only membership, the exact-match
rule and the highlight markers are compared; bm25's own order stays in the SQLite-only tests.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from notesmcp.cache.unified import UnifiedCache
from tests.databases import fresh_postgres_dsn, make_postgres_cache, make_sqlite_cache

_NOW = datetime(2026, 12, 1, tzinfo=UTC)
_FILLER = [f"Filler note {n}" for n in range(17)]
# id: (title, body, project, tags, source, external_id, raw_payload)
_ITEMS: dict[str, tuple[str, str, str | None, tuple[str, ...], str, str | None, str | None]] = {
    "rent": ("Pay rent", "Transfer before the first.", "home", (), "local", None, None),
    "pay": ("Payment schedule", "Monthly payments for the flat.", "home", (), "local", None, None),
    "bills": (
        "Utility bills",
        "Pay rent and bills together.",
        "home",
        ("urgent",),
        "local",
        None,
        None,
    ),
    "groceries": ("Groceries", "Milk, eggs, bread.", None, ("errand",), "local", None, None),
    "cafe": ("Café visit", "Meet at the café on Main.", None, (), "local", None, None),
    "issue": ("Fix login", "Crash on submit.", "work", (), "github", "#42", '{"state": "open"}'),
    "run": ("Running plan", "Runner shoes and runs.", None, ("health",), "local", None, None),
    "the": ("The report", "Notes on the quarter.", "work", (), "local", None, None),
    "azure": ("Deploy", "Pipeline.", "work", (), "azure", "1234", '{"state": "Active"}'),
    "household": ("Clean garage", "Sweep.", "home", (), "local", None, None),
    "mark": (
        "Markdown",
        "A [link](https://example.com) and **bold** rent.",
        None,
        (),
        "local",
        None,
        None,
    ),
    "past": ("Old rent receipt", "Paid in 2024.", "home", (), "local", None, None),
    "broken": ("Broken payload", "Sync row.", None, (), "todoist", "9", "not json {"),
}
_PROJECTS = {"home": "Household", "work": "Work"}
# Porter (SQLite) reduces "pay" to "pai", so its prefix also finds "Paid"; Snowball (Postgres)
# keeps "pay", so it finds "Payment" and "payload" from the index rather than the title fallback.
# Query -> (found on SQLite only, found on Postgres only); any other difference fails.
STEMMER_DIFFERENCES = {
    "pay": ({"past"}, set()),
    "pay rent": ({"past"}, set()),
    'pay" OR 1': ({"past"}, {"pay", "broken"}),
}
QUERIES = [
    "rent",
    "pay",
    "pay rent",
    "#42",
    "urgent",
    "household",
    "café",
    'pay" OR 1',
    "rent OR groceries",
    "rent NOT bills",
    "running",
    "the",
    "broken",
    "a",
]


async def _seed(cache: UnifiedCache) -> None:
    for project_id, name in _PROJECTS.items():
        await cache.upsert_project(id=project_id, source="local", external_id=None, name=name)
    tags = {
        tag: await cache.upsert_tag(id=f"t-{tag}", name=tag)
        for item in _ITEMS.values()
        for tag in item[3]
    }
    rows = list(_ITEMS.items()) + [
        (f"f{n}", (title, "Nothing to see.", None, (), "local", None, None))
        for n, title in enumerate(_FILLER)
    ]
    for age, (item_id, (title, body, project, item_tags, source, ext, raw)) in enumerate(rows):
        stored = await cache.upsert_item(
            id=item_id,
            source=source,
            external_id=ext,
            title=title,
            body=body,
            project_id=project,
            created_at=_NOW - timedelta(days=age),
            updated_at=_NOW - timedelta(days=age),
            raw_payload=raw,
        )
        for tag in item_tags:
            await cache.add_item_tag(item_id=stored, tag_id=tags[tag])


async def _search(cache: UnifiedCache, text: str) -> list[tuple[dict[str, Any], str]]:
    return await cache.search_items_with_snippets(text, limit=50)


async def test_both_backends_find_the_same_items(postgres_container: Any, tmp_path: Path) -> None:
    sqlite = make_sqlite_cache(tmp_path / "search.db")
    postgres = make_postgres_cache(await fresh_postgres_dsn(postgres_container))
    found: dict[str, dict[str, set[str]]] = {}
    for name, cache in (("sqlite", sqlite), ("postgres", postgres)):
        await cache.open()
        try:
            await cache.migrate()
            await _seed(cache)
            assert len(await cache.find_item_rows(limit=100)) == 30
            found[name] = {q: {row["id"] for row, _ in await _search(cache, q)} for q in QUERIES}
        finally:
            await cache.close()

    differing = {
        q: (found["sqlite"][q] - found["postgres"][q], found["postgres"][q] - found["sqlite"][q])
        for q in QUERIES
        if found["sqlite"][q] != found["postgres"][q]
    }
    assert differing == STEMMER_DIFFERENCES
    assert found["sqlite"]["rent"] >= {"rent", "bills", "mark", "past"}
    assert found["sqlite"]["#42"] == {"issue"}
    assert found["sqlite"]["household"] >= {"rent", "pay", "household"}
    assert found["sqlite"]["café"] == {"cafe"}
    assert found["sqlite"]["broken"] == {"broken"}
    # One letter is the word itself (and titles holding it), never every word that starts with it.
    assert "mark" in found["sqlite"]["a"] and "bills" not in found["sqlite"]["a"]


async def test_an_exact_title_ranks_first_and_hits_are_highlighted(
    postgres_container: Any, tmp_path: Path
) -> None:
    for cache in (
        make_sqlite_cache(tmp_path / "rank.db"),
        make_postgres_cache(await fresh_postgres_dsn(postgres_container)),
    ):
        await cache.open()
        try:
            await cache.migrate()
            await _seed(cache)
            hits = await _search(cache, "pay rent")
            assert hits[0][0]["id"] == "rent", cache._db.backend
            snippets = {row["id"]: snip for row, snip in await _search(cache, "rent")}
            assert "[" in snippets["bills"] and "]" in snippets["bills"], snippets["bills"]
            # Markdown is flattened before highlighting: no link syntax reaches the reader.
            assert "](" not in snippets["mark"] and "**" not in snippets["mark"]
            assert await cache.get_fts_status() == type(await cache.get_fts_status())(
                items=30, indexed=30
            )
        finally:
            await cache.close()


_HANDBOOK = (
    "On call starts with the pager and a quick look at the open incidents before anything else. "
    "The steps live at https://wiki.example.com/runbooks/platform and the escalation list says "
    "to escalate after fifteen minutes without an answer from the owning team on call."
)


async def test_a_snippet_comes_from_the_body_and_marks_where_it_was_cut(
    postgres_container: Any, tmp_path: Path
) -> None:
    for cache in (
        make_sqlite_cache(tmp_path / "snip.db"),
        make_postgres_cache(await fresh_postgres_dsn(postgres_container)),
    ):
        await cache.open()
        try:
            await cache.migrate()
            await cache.upsert_item(
                id="oncall",
                source="local",
                external_id=None,
                title="On-call handbook",
                body=_HANDBOOK,
                created_at=_NOW,
                updated_at=_NOW,
            )
            snippet = {q: (await _search(cache, q))[0][1] for q in ("runbooks", "escalation")}
            backend = cache._db.backend
            # A word only inside an address is found in the body, so the body is what is shown.
            assert "handbook" not in snippet["runbooks"], (backend, snippet)
            # A window inside a long body says the text goes on at both ends.
            middle = snippet["escalation"]
            assert middle.startswith("…") and middle.endswith("…"), (backend, middle)
            assert "[escalation]" in middle, (backend, middle)
        finally:
            await cache.close()


async def test_renaming_a_project_or_tag_reindexes_its_items(postgres_container: Any) -> None:
    cache = make_postgres_cache(await fresh_postgres_dsn(postgres_container))
    await cache.open()
    try:
        await cache.migrate()
        await _seed(cache)
        await cache.upsert_project(id="home", source="local", external_id=None, name="Residence")
        assert {row["id"] for row, _ in await _search(cache, "residence")} >= {"rent", "pay"}
        await cache.rename_tag("t-urgent", "critical")
        assert {row["id"] for row, _ in await _search(cache, "critical")} == {"bills"}
        await cache.rebuild_fts()
        await cache.optimize_fts()
        assert {row["id"] for row, _ in await _search(cache, "critical")} == {"bills"}
    finally:
        await cache.close()
