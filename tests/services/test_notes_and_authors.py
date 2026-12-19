"""E7 (design E07): unlinked mentions, who created an item, highlighted code blocks."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services.items import item_view
from notesmcp.services.markdown import render_markdown
from tests.web.conftest import _build_aggregator

AGENT = Actor(prefix="nmk_x", label="Claude Desktop", scope="write")


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_s01_a_note_naming_the_title_without_a_link_is_a_mention(
    agg: AggregatorService,
) -> None:
    target = await agg.add_item(title="Draft pricing page", is_task=False)
    plain = await agg.add_item(
        title="Call notes", body="See draft pricing page for numbers", is_task=False
    )
    await agg.add_item(title="Linked already", body="See [[Draft pricing page]]", is_task=False)
    await agg.add_item(title="Unrelated", body="Nothing here", is_task=False)
    view = await item_view(agg, str(target.id))
    assert [m["id"] for m in view["mentioned_in"]] == [str(plain.id)]


async def test_s02_short_titles_archived_notes_and_the_item_itself_are_skipped(
    agg: AggregatorService,
) -> None:
    short = await agg.add_item(title="API", is_task=False)
    await agg.add_item(title="Uses the API a lot", is_task=False, body="the api")
    assert (await item_view(agg, str(short.id)))["mentioned_in"] == []
    target = await agg.add_item(title="Roadmap Q4", is_task=False, body="Roadmap Q4 is this note")
    gone = await agg.add_item(title="Old", body="roadmap q4", is_task=False)
    await agg.archive_item(gone.id)
    assert (await item_view(agg, str(target.id)))["mentioned_in"] == []


async def test_s02b_notes_every_list_hides_are_not_offered_as_mentions(
    agg: AggregatorService,
) -> None:
    # Same rule as lists and search: an archived project's notes and snoozed notes stay hidden.
    target = await agg.add_item(title="Vendor contract", is_task=False)
    shown = await agg.add_item(title="Shown", body="the vendor contract renews", is_task=False)
    old = await agg.create_project("Old work")
    await agg.add_item(
        title="In old work", body="vendor contract draft", is_task=False, project_id=old.id
    )
    await agg.archive_project(old.id)
    later = await agg.add_item(title="Later", body="vendor contract later", is_task=False)
    await agg.snooze(later.id, datetime.now(UTC) + timedelta(days=3))
    view = await item_view(agg, str(target.id))
    assert [m["id"] for m in view["mentioned_in"]] == [str(shown.id)]


async def test_s02c_only_a_body_naming_the_title_is_a_mention_on_either_backend(
    agg: AggregatorService,
) -> None:
    # The phrase index looks in more than the body on Postgres; the answer must not.
    target = await agg.add_item(title="Quarterly vendor review", is_task=False)
    body = await agg.add_item(title="Body", body="see the quarterly vendor review", is_task=False)
    await agg.add_item(title="Quarterly vendor review notes", body="nothing", is_task=False)
    await agg.add_item(
        title="Tagged", body="other words", is_task=False, tags=["quarterly vendor review"]
    )
    view = await item_view(agg, str(target.id))
    assert [m["id"] for m in view["mentioned_in"]] == [str(body.id)]


async def test_s03_percent_and_underscore_in_a_title_are_literal(agg: AggregatorService) -> None:
    target = await agg.add_item(title="100%_done list", is_task=False)
    await agg.add_item(title="Other", body="a 100%_done list here", is_task=False)
    await agg.add_item(title="Decoy", body="1000xdone list", is_task=False)
    view = await item_view(agg, str(target.id))
    assert [m["title"] for m in view["mentioned_in"]] == ["Other"]


async def test_s03b_a_mention_is_the_title_as_words_in_any_case(agg: AggregatorService) -> None:
    target = await agg.add_item(title="Token refresh (v2)", is_task=False)
    await agg.add_item(title="Hit", body="We shipped TOKEN REFRESH (V2) today", is_task=False)
    await agg.add_item(title="Inside a word", body="xtoken refresh (v2)", is_task=False)
    await agg.add_item(title="Words apart", body="token, then refresh (v2)", is_task=False)
    view = await item_view(agg, str(target.id))
    assert [m["title"] for m in view["mentioned_in"]] == ["Hit"]
    symbols = await agg.add_item(title="!!!!", is_task=False)
    await agg.add_item(title="Loud", body="!!!!", is_task=False)
    assert (await item_view(agg, str(symbols.id)))["mentioned_in"] == []


async def test_s04_the_creator_is_reported_for_agents_and_for_you(agg: AggregatorService) -> None:
    mine = await agg.add_item(title="Mine", is_task=False)
    with acting_as(AGENT):
        theirs = await agg.add_item(title="Summary of vendor call", is_task=False)
    assert (await item_view(agg, str(theirs.id)))["created_by"] == {
        "actor": "Claude Desktop",
        "is_agent": True,
    }
    assert (await item_view(agg, str(mine.id)))["created_by"]["is_agent"] is False
    authors = await agg.cache.get_creators_by_ids([str(mine.id), str(theirs.id), "missing"])
    assert set(authors) == {str(mine.id), str(theirs.id)}


def test_s05_highlighted_code_is_one_pre_with_token_classes() -> None:
    html = render_markdown("```python\nprint('a')  # hi\n```")
    assert html.count("<pre") == 1 and html.count("</pre>") == 1
    assert 'class="hl"' in html and 'class="c1"' in html and 'class="language-python"' in html
    assert "highlight" not in html.split("<code")[0]


def test_s06_unknown_or_missing_languages_stay_plain_and_escaped() -> None:
    plain = render_markdown("```\n<b>x</b>\n```")
    assert "&lt;b&gt;x&lt;/b&gt;" in plain and plain.count("<pre") == 1
    odd = render_markdown("```nosuchlang\n<i>\n```")
    assert "&lt;i&gt;" in odd and odd.count("<pre") == 1
