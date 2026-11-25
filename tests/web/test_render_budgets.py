"""Long lists are drawn a page at a time, so a large dataset cannot freeze a page.

Measured with 20,000 items: drawing the Tree's "No parent" group in one go produced 279,000 DOM
nodes and a 620 ms long task. These checks keep the paging in place; the numbers are in
``claudedocs/audit-performance-web.md``.
"""

from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static"


def test_the_tree_draws_items_without_a_parent_a_page_at_a_time() -> None:
    js = (STATIC / "graph.js").read_text(encoding="utf-8")
    page = re.search(r"LOOSE_PAGE = (\d+)", js)
    assert page and 0 < int(page.group(1)) <= 500
    assert "loose.slice(0, looseShown)" in js
    assert "loose.map(function (n) { return row(n, 0); })" not in js
    assert "data-more-loose" in js


def test_the_tasks_list_draws_a_page_at_a_time() -> None:
    js = (STATIC / "tasks.js").read_text(encoding="utf-8")
    assert "rows = rows.slice(0, state.shown);" in js
