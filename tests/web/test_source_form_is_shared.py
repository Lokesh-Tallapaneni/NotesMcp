"""A source's sign-in form is drawn and read in one place (S4-03).

Settings > Sources and Connect a source each built the credential inputs from the field list
and read them back, and had drifted: the wizard had no Remove for an optional saved value and
worded "leave blank to keep" differently. A new kind of field would have had to be added twice.
"""

from __future__ import annotations

from pathlib import Path

import notesmcp

WEB = Path(notesmcp.__file__).parent / "web"


def test_both_pages_draw_and_read_the_source_form_through_one_helper() -> None:
    for page in ("settings.js", "connect.js"):
        js = (WEB / "static" / page).read_text(encoding="utf-8")
        assert "NM.sourceForm.fieldsHtml(" in js, page
        assert "NM.sourceForm.read(" in js, page
        assert 'f.kind === "secret"' not in js, page


def test_the_connect_page_loads_the_shared_helper() -> None:
    html = (WEB / "templates" / "connectpage.html").read_text(encoding="utf-8")
    assert "/static/sourceactions.js" in html
