"""The Tasks toolbar keeps its controls in two menus; tests open the one they need first."""

from __future__ import annotations

from typing import Any


def _open(page: Any, button_id: str) -> Any:
    button = page.locator(f"#{button_id}")
    if button.get_attribute("aria-expanded") != "true":
        button.click()
    return page.locator(f"#{button.get_attribute('aria-controls')}")


def open_filter(page: Any) -> Any:
    """Assigned to me, Show done and Source."""
    return _open(page, "open-filter")


def open_display(page: Any) -> Any:
    """Group by, List or Board, and Order."""
    return _open(page, "open-display")


def pick(row: Any) -> None:
    """Selects one Tasks row as a person does with the keyboard; its box shows from then on."""
    row.focus()
    row.press("Shift+X")
