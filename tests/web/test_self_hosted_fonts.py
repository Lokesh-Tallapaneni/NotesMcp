"""Fonts come from this server: no page asks a third-party font host, and assets cache well."""

from __future__ import annotations

import re
import struct
from pathlib import Path

import pytest

from tests.web.conftest import client  # noqa: F401

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
FONTS = WEB / "static" / "fonts"
CSS = (WEB / "static" / "ds.css").read_text(encoding="utf-8")
EXTERNAL = re.compile(r"fonts\.googleapis\.com|fonts\.gstatic\.com|use\.typekit|fonts\.bunny", re.I)


@pytest.mark.parametrize(
    "template", sorted(WEB.joinpath("templates").rglob("*.html")), ids=lambda p: p.name
)
def test_no_template_loads_fonts_from_another_host(template: Path) -> None:
    assert EXTERNAL.search(template.read_text(encoding="utf-8")) is None


def test_the_stylesheet_declares_every_self_hosted_face_with_swap() -> None:
    urls = re.findall(r'url\("fonts/([^"]+)"\)', CSS)
    assert sorted(urls) == sorted(p.name for p in FONTS.glob("*.woff2"))
    assert CSS.count("@font-face") == len(urls) and CSS.count("font-display: swap") == len(urls)
    assert 'font-family: "Inter"' in CSS and 'font-family: "JetBrains Mono"' in CSS


@pytest.mark.parametrize("font", sorted(FONTS.glob("*.woff2")), ids=lambda p: p.name)
def test_each_font_is_a_real_woff2_of_sane_size(font: Path) -> None:
    head = font.read_bytes()[:14]
    signature, _flavor, length, _tables = struct.unpack(">4sIIH", head)
    assert signature == b"wOF2" and length == font.stat().st_size
    assert 1_000 < length < 200_000


def test_the_licences_ship_beside_the_fonts() -> None:
    for name in ("inter-OFL.txt", "jetbrainsmono-OFL.txt"):
        assert "SIL Open Font License" in (FONTS / name).read_text(encoding="utf-8")


def test_the_page_policy_allows_fonts_only_from_this_server(client) -> None:  # noqa: F811
    policy = client.get("/today").headers["content-security-policy"]
    assert "font-src 'self'" in policy and EXTERNAL.search(policy) is None


def test_versioned_assets_and_fonts_are_cached_for_good(client) -> None:  # noqa: F811
    assert "immutable" in client.get("/static/ds.css?v=1").headers["cache-control"]
    font = client.get("/static/fonts/inter-latin-v20.woff2")
    assert font.status_code == 200 and "immutable" in font.headers["cache-control"]
    assert "woff2" in font.headers["content-type"]
    assert "immutable" not in client.get("/static/ds.css").headers.get("cache-control", "")


@pytest.mark.parametrize("family", ["inter", "jetbrainsmono"])
def test_each_family_ships_the_non_latin_subsets(family: str) -> None:
    names = {p.name.rsplit("-v", 1)[0] for p in FONTS.glob(f"{family}-*.woff2")}
    assert {f"{family}-cyrillic", f"{family}-greek", f"{family}-vietnamese"} <= names


def test_every_face_names_its_characters_so_only_needed_subsets_download() -> None:
    faces = re.findall(r"@font-face \{(.*?)\}", CSS, re.S)
    assert faces and all("unicode-range:" in f for f in faces)
    latin = [f for f in faces if re.search(r"-latin-v\d+\.woff2", f)]
    # Cyrillic (U+0400-04FF) and Greek (U+0370-03FF) letters are never in the Latin subset.
    assert latin and all("U+0400" not in f and "U+0370" not in f for f in latin)
