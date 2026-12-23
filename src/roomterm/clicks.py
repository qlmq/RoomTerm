"""The mouse clicks on tabs and tab bars, and the actions chosen for them."""

from __future__ import annotations

from dataclasses import dataclass

from roomterm import settings
from roomterm.i18n import tr

SETTING = "clicks"  # Click ID -> action ID, for those that differ from the default.

_ON_TAB = ("rename", "close", "detach", "none")
_ON_BAR = ("new_tab", "reopen", "detach_all", "none")


@dataclass(frozen=True)
class Click:
    id: str
    text: str
    default: str
    actions: tuple[str, ...]


def clicks() -> list[Click]:
    return [
        Click("tab_double", tr("Double-click on a tab"), "rename", _ON_TAB),
        Click("tab_middle", tr("Middle-click on a tab"), "close", _ON_TAB),
        Click("bar_double", tr("Double-click beside the tabs"), "new_tab", _ON_BAR),
        Click("bar_middle", tr("Middle-click beside the tabs"), "reopen", _ON_BAR),
    ]


def action_texts() -> dict[str, str]:
    return {
        "rename": tr("Rename the tab"),
        "close": tr("Close the tab"),
        "detach": tr("Detach the tab"),
        "new_tab": tr("Open a new tab"),
        "reopen": tr("Reopen the tab closed last"),
        "detach_all": tr("Detach all tabs of the bar"),
        "none": tr("Do nothing"),
    }


def load() -> dict[str, str]:
    """The action of every click."""
    saved = settings.get(SETTING, {})
    return {
        click.id: own if (own := saved.get(click.id)) in click.actions else click.default
        for click in clicks()
    }


def to_settings(actions: dict[str, str]) -> dict[str, dict[str, str]]:
    changed = {c.id: actions[c.id] for c in clicks() if actions[c.id] != c.default}
    return {SETTING: changed}
