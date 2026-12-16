"""An item shows only the properties it has; tests add an unset one from the menu first."""

from __future__ import annotations

from typing import Any

CONTROLS = {
    "Due date": "#due-btn",
    "Plan for": "#plan-sel",
    "Repeat": "#repeat-sel",
    "Priority": "#prio-sel",
    "Assignee": "#assignee-btn",
    "Project": '#meta [data-pal="move"]',
}


def show_property(page: Any, label: str) -> Any:
    """The control for ``label``, added through Add property when the item has no value for it yet.

    Adding a button property (due date, assignee, project) also opens it, as a click on it would.
    """
    control = page.locator(CONTROLS[label])
    page.locator(f"{CONTROLS[label]}, #add-prop").first.wait_for()
    if not control.count():
        page.get_by_role("button", name="Add property").click()
        page.get_by_role("menu", name="Add property").get_by_role("menuitem", name=label).click()
    return control
