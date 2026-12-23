"""No browser test waits on a Promise with wait_for_function: it would pass without checking."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_WAIT = re.compile(r"wait_for_function\(\s*((?:\"[^\"]*\"\s*)+)", re.MULTILINE)
_ASYNC = re.compile(r"\basync\b|\bfetch\(|\.then\(")
# A browser comes from Playwright itself (imported anywhere, either quote style) or from the
# shared helpers that launch one.
_BROWSER = re.compile(
    r"""importorskip\(["']playwright|^\s*(?:from|import) playwright|\b_launch\b|"""
    r"\b_in_browser_thread\b",
    re.MULTILINE,
)


def test_no_wait_for_function_predicate_returns_a_promise() -> None:
    found = [
        f"{path.name}: {match.group(1)[:80]}"
        for path in sorted(Path(__file__).parent.glob("*.py"))
        for match in _WAIT.finditer(path.read_text(encoding="utf-8"))
        if _ASYNC.search(match.group(1))
    ]
    assert found == [], "use _waits.wait_for_fetched for a predicate that awaits: " + str(found)


def test_every_browser_test_file_is_marked_e2e() -> None:
    """A file that drives a browser carries ``pytestmark = pytest.mark.e2e``, so ``-m "not e2e"``
    really leaves the browser out (test_row_defaults once ran unmarked)."""
    unmarked = [
        path.name
        for path in sorted(Path(__file__).parent.glob("test_*.py"))
        if path.name != Path(__file__).name  # this guard names the patterns, it runs none
        and _BROWSER.search(text := path.read_text(encoding="utf-8"))
        and not re.search(r"^pytestmark = .*pytest\.mark\.e2e", text, re.MULTILINE)
    ]
    assert unmarked == []


@pytest.mark.parametrize(
    "source",
    [
        "def test_x():\n    from playwright.sync_api import sync_playwright\n",
        "pw = pytest.importorskip('playwright.sync_api')\n",
        "from tests.e2e.test_ui_smoke import _launch\n",
    ],
)
def test_the_guard_sees_every_way_a_file_drives_a_browser(source: str) -> None:
    assert _BROWSER.search(source)
