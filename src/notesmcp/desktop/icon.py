"""The NotesMCP mark (the Android launcher icon: a light "N" on ink) as a Pillow image."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from PIL.Image import Image

INK: Final[str] = "#16140f"
PAPER: Final[str] = "#fbfaf8"
# The Android vector's "N", on its 108-unit viewport, as three straight-edged shapes.
_N_SHAPES: Final[tuple[tuple[tuple[float, float], ...], ...]] = (
    ((41.6, 39.7), (47.6, 39.7), (47.6, 68.3), (41.6, 68.3)),
    ((60.4, 39.7), (66.4, 39.7), (66.4, 68.3), (60.4, 68.3)),
    ((41.6, 39.7), (48.1, 39.7), (66.4, 68.3), (59.8, 68.3)),
)
_VIEW_MIN: Final[float] = 26.0  # crop the viewport so the mark fills a small tray icon
_VIEW_SIZE: Final[float] = 56.0


def draw_mark(size: int) -> Image:
    """The mark as a square RGBA image ``size`` pixels wide."""
    from PIL import Image, ImageDraw

    scale = 4  # draw large, then shrink, for smooth edges without anti-aliasing support
    big = size * scale
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=big * 0.22, fill=INK)
    unit = big / _VIEW_SIZE
    for shape in _N_SHAPES:
        draw.polygon(
            [((x - _VIEW_MIN) * unit, (y - _VIEW_MIN) * unit) for x, y in shape], fill=PAPER
        )
    return image.resize((size, size), Image.Resampling.LANCZOS)


__all__ = ["draw_mark"]
