"""A static script nothing loads is dead weight; the auth pages version their stylesheet."""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
STATIC = WEB / "static"


def _everything_that_can_name_a_script() -> str:
    parts = [p.read_text(encoding="utf-8") for p in (WEB / "templates").rglob("*.html")]
    parts += [p.read_text(encoding="utf-8") for p in WEB.rglob("*.py")]
    parts += [p.read_text(encoding="utf-8") for p in STATIC.glob("*.js")]
    return "\n".join(parts)


def test_every_static_script_is_loaded_by_something() -> None:
    text = _everything_that_can_name_a_script()
    unused = [p.name for p in sorted(STATIC.glob("*.js")) if f"/static/{p.name}" not in text]
    assert unused == []


def test_the_sign_in_and_setup_pages_version_the_stylesheet() -> None:
    page = (WEB / "templates" / "authbase.html").read_text(encoding="utf-8")
    assert '/static/ds.css?v={{ asset_v }}"' in page


def test_the_asset_version_is_not_recomputed_for_every_use_in_a_page(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from pathlib import Path

    from notesmcp.web.pages import _render

    stats = 0
    real = Path.stat

    def counting(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal stats
        stats += 1
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", counting)
    _render._asset_version()
    first = stats
    for _ in range(20):
        _render._asset_version()
    assert first > 0 and stats == first, f"{stats - first} extra stats for 20 more uses"
