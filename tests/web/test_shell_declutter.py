"""The page shell: source list, phone tab bar, where the + button shows, Today's sections."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.web.app import create_app
from tests.databases import make_cache
from tests.web.conftest import client  # noqa: F401


async def _service(names: list[str], **settings_values: object) -> AggregatorService:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings(**settings_values)
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=names, cache=cache, settings=settings, credential_store=store
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store
    )


def _render_shell(nav: str, *, pages_in_use: list[str] | None) -> str:
    """The shell alone, drawn with a chosen set of pages in use."""
    from jinja2 import Environment, FileSystemLoader

    templates = Path(__file__).resolve().parents[2] / "src/notesmcp/web/templates"
    env = Environment(loader=FileSystemLoader(templates), autoescape=True)
    return env.get_template("shell.html").render(nav=nav, pages_in_use=pages_in_use)


def _body_tag(html: str) -> str:
    match = re.search(r"<body[^>]*>", html)
    assert match, "no <body> tag"
    return match.group(0)


def _tabbar(html: str) -> str:
    """The bar as a phone shows it: tabs that are not chosen are drawn hidden, so drop them."""
    bar = html[
        html.index('<nav class="tabbar"') : html.index("</nav>", html.index('<nav class="tabbar"'))
    ]
    return re.sub(r"<a [^>]*\bhidden\b[^>]*>.*?</a>", "", bar, flags=re.S)


def test_the_shell_names_the_enabled_sources_so_chips_are_decided_on_first_paint(client) -> None:  # noqa: F811
    assert 'data-sources="local"' in _body_tag(client.get("/today").text)


def test_two_connected_sources_are_both_named_in_the_shell(tmp_path: Path) -> None:
    svc = asyncio.run(
        _service(
            ["local", "github"],
            provider_credentials={
                "NOTESMCP_GITHUB_TOKEN": "ghp_test",
                "NOTESMCP_GITHUB_LOGIN": "acme",
                "NOTESMCP_GITHUB_OWNERS": "acme",
            },
        )
    )
    body = _body_tag(TestClient(create_app(service=svc)).get("/tasks").text)
    assert 'data-sources="local,github"' in body


def test_a_source_with_no_credentials_is_not_named_in_the_shell() -> None:
    # Every provider is registered so Settings can connect it; only a connected one counts.
    svc = asyncio.run(_service(["local", "github", "todoist"]))
    body = _body_tag(TestClient(create_app(service=svc)).get("/tasks").text)
    assert 'data-sources="local"' in body


def test_the_phone_tab_bar_is_today_inbox_tasks_notes_and_menu(client) -> None:  # noqa: F811
    bar = _tabbar(client.get("/today").text)
    assert re.findall(r'<a href="(/[a-z]+)"', bar) == ["/today", "/inbox", "/tasks", "/notes"]
    assert 'id="tab-menu"' in bar and 'aria-controls="side"' in bar
    assert "/upcoming" not in bar and "/map" not in bar and "/search" not in bar


def test_upcoming_and_map_stay_reachable_in_the_sidebar(client) -> None:  # noqa: F811
    html = client.get("/today").text
    side = html[html.index('<aside class="side"') : html.index("</aside>")]
    assert 'href="/upcoming"' in side and 'href="/map"' in side


def test_there_is_no_separate_floating_menu_button_and_search_is_a_header_icon(client) -> None:  # noqa: F811
    html = client.get("/today").text
    assert 'id="menu-btn"' not in html
    assert 'class="phone-search" href="/search"' in html


@pytest.mark.parametrize("path", ["/today", "/inbox", "/tasks", "/upcoming", "/projects"])
def test_the_add_button_shows_where_adding_is_the_natural_action(client, path: str) -> None:  # noqa: F811
    html = client.get(path).text
    assert 'class="fab"' in html and "has-fab" in _body_tag(html)


@pytest.mark.parametrize(
    "path",
    [
        "/map",
        "/insights",
        "/sources",
        "/review",
        "/search",
        "/agents",
        "/activity",
        "/archive",
        "/welcome",
        "/notes",
        "/tags",
        "/records",
        "/records/some-project/Job",
        "/record/some-record",
    ],
)
def test_the_add_button_is_hidden_where_adding_is_not_the_point(client, path: str) -> None:  # noqa: F811
    html = client.get(path).text
    assert 'class="fab"' not in html and "has-fab" not in _body_tag(html)


def test_the_item_page_has_no_add_button(client) -> None:  # noqa: F811
    item = client.post("/api/v1/items", json={"title": "Call Sam", "is_task": True}).json()
    html = client.get(f"/item/{item['id']}").text
    assert 'class="fab"' not in html


def test_today_has_no_rest_of_the_week_section_but_links_to_upcoming(client) -> None:  # noqa: F811
    html = client.get("/today").text
    assert "Rest of this week" not in html and 'id="week"' not in html
    # Drawn hidden: today.js shows it, with a count, only when something is due later this week.
    assert '<a class="link" href="/upcoming" id="see-upcoming" hidden></a>' in html


@pytest.mark.parametrize("section", ["hold-sec", "snz-sec", "pin-sec"])
def test_today_sections_that_may_be_empty_start_hidden(client, section: str) -> None:  # noqa: F811
    html = client.get("/today").text
    assert re.search(rf'<section [^>]*id="{section}" hidden>', html)


def test_the_today_api_still_returns_the_rest_of_the_week(client) -> None:  # noqa: F811
    assert "rest_of_week" in client.get("/api/ui/today/view").json()


def test_nav_badges_have_words_for_screen_readers(client) -> None:  # noqa: F811
    html = client.get("/today").text
    assert '<span class="count" data-count="inbox" aria-hidden="true">' in html
    assert '<span class="sr-only" data-count-label="inbox">' in html
    menu = re.search(r'<button type="button" class="tab-menu"[^>]*>', html)
    assert menu and "aria-label" not in menu.group(0)
    assert 'data-count-label="review"' in html[menu.end() : html.index("</button>", menu.end())]


def test_offline_is_a_slim_status_chip(client) -> None:  # noqa: F811
    chip = '<div id="offline" class="status-chip" role="status" hidden>'
    assert chip in client.get("/today").text


def test_tasks_has_one_add_and_no_peek_until_a_row_is_picked(client) -> None:  # noqa: F811
    html = client.get("/tasks").text
    assert "New task</button>" not in html.split('id="task-cols"')[0]
    assert '<aside class="panel task-peek" id="peek" aria-label="Task" hidden></aside>' in html


def test_only_the_badges_that_mean_needs_you_exist(client) -> None:  # noqa: F811
    """Tasks and Notes would count everything; Inbox, Review, Today and Agents mean "needs you"."""
    html = client.get("/today").text
    side = html[html.index('<aside class="side"') : html.index("</aside>")]
    keys = set(re.findall(r'data-count="(\w+)"', side))
    assert keys == {"inbox", "review", "today", "agents"}


def _menu_button(bar: str) -> str:
    match = re.search(r'<button[^>]*id="tab-menu"[^>]*>', bar)
    assert match, "no Menu tab"
    return match.group(0)


@pytest.mark.parametrize(
    "path",
    [
        "/projects",
        "/tree",
        "/map",
        "/insights",
        "/tags",
        "/activity",
        "/agents",
        "/upcoming",
    ],
)
def test_on_a_page_that_lives_in_menu_the_menu_tab_is_marked_current(client, path: str) -> None:  # noqa: F811
    bar = _tabbar(client.get(path).text)
    assert 'aria-current="true"' in _menu_button(bar)
    assert 'aria-current="page"' not in bar


@pytest.mark.parametrize("path", ["/today", "/inbox", "/tasks", "/notes", "/search"])
def test_on_a_tab_page_or_search_the_menu_tab_is_not_current(client, path: str) -> None:  # noqa: F811
    assert "aria-current" not in _menu_button(_tabbar(client.get(path).text))


def test_the_current_menu_tab_is_drawn_like_a_current_tab() -> None:
    css = (Path(__file__).parents[2] / "src/notesmcp/web/static/ds.css").read_text(encoding="utf-8")
    assert '.tabbar .tab-menu[aria-current="true"]' in css


def _side(html: str) -> str:
    return html[html.index('<aside class="side"') : html.index("</aside>")]


def test_the_sidebar_opens_with_six_views_then_projects_then_more(client) -> None:  # noqa: F811
    side = _side(client.get("/today").text)
    top = side[side.index('<nav aria-label="Primary">') : side.index('class="side-projects"')]
    assert re.findall(r'href="(/[a-z]+)"', top) == [
        "/today",
        "/inbox",
        "/upcoming",
        "/tasks",
        "/notes",
        "/agents",
    ]
    assert side.index('class="side-projects"') < side.index('class="nav-more"')
    assert 'href="/projects"' in side[side.index('class="side-projects"') :]


def test_every_other_page_folds_under_more_which_still_counts_review(client) -> None:  # noqa: F811
    side = _side(client.get("/today").text)
    more = side[side.index('<details class="nav-more"') : side.index("</details>")]
    pages = re.findall(r'href="(/[a-z]+)"', more)
    assert pages == [
        "/review",
        "/records",
        "/tree",
        "/map",
        "/insights",
        "/tags",
        "/activity",
        "/sources",
        "/archive",
        "/settings",
    ]
    summary = more[more.index("<summary") : more.index("</summary>")]
    assert 'data-count="review"' in summary and 'data-count-label="review"' in summary
    assert '<details class="nav-more" open' not in side


@pytest.mark.parametrize("path", ["/map", "/activity", "/review"])
def test_more_starts_open_on_a_page_it_holds(client, path: str) -> None:  # noqa: F811
    assert '<details class="nav-more" open' in _side(client.get(path).text)


def test_agents_shows_before_the_first_agent_is_added() -> None:
    link = re.search(
        r'<a class="nav-link" href="/agents"[^>]*>', _render_shell("today", pages_in_use=[])
    )
    assert link and " hidden" not in link.group(0) and "data-in-use" not in link.group(0)


@pytest.mark.parametrize("key", ["review", "records"])
def test_a_page_not_yet_in_use_starts_hidden_in_the_sidebar(key: str) -> None:
    html = _render_shell("today", pages_in_use=[])
    link = re.search(rf'<a class="nav-link" href="/{key}"[^>]*>', html)
    assert link and f'data-in-use="{key}"' in link.group(0) and " hidden" in link.group(0)


def test_pages_in_use_and_the_open_page_are_shown() -> None:
    html = _render_shell("records", pages_in_use=["agents"])
    for key in ("agents", "records"):
        link = re.search(rf'<a class="nav-link" href="/{key}"[^>]*>', html)
        assert link and " hidden" not in link.group(0)
    review = re.search(r'<a class="nav-link" href="/review"[^>]*>', html)
    assert review and " hidden" in review.group(0)


def test_before_the_server_knows_every_page_is_shown() -> None:
    html = _render_shell("today", pages_in_use=None)
    assert not re.search(r'<a class="nav-link"[^>]* hidden', html)
