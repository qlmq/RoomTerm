"""Which buttons the toolbar has, from left to right.

Each is known by a name: that of its command, `shell:` with the name of a shell, or that
of a gap. Only gaps can be there more than once.
"""

from __future__ import annotations

from collections.abc import Iterable

from roomterm import settings
from roomterm.i18n import tr
from roomterm.profiles import ProfileSet
from roomterm.shortcuts import commands

SETTING = "toolbar"

SEPARATOR = "separator"
SPACE = "space"  # Takes all the room there is: what follows is at the right.
GAPS = (SEPARATOR, SPACE)

_SHELL = "shell:"
_TOOLS = (SEPARATOR, "split_right", "split_down", SPACE, "color_scheme", "settings")


def shell_button(shell: str) -> str:
    return f"{_SHELL}{shell}"


def shell_of(button: str) -> str | None:
    """The name of the shell that the button is for, if it is for one."""
    return button.removeprefix(_SHELL) if button.startswith(_SHELL) else None


def icon_name(button: str) -> str:
    """The icon of a command or gap."""
    return "shield" if button == "reopen_elevated" else button.replace("_", "-")


def texts(profiles: ProfileSet) -> dict[str, str]:
    """All buttons there can be, with what they are called."""
    return {
        SEPARATOR: tr("Separator"),
        SPACE: tr("Flexible space"),
        **{shell_button(profile.name): profile.name for profile in profiles.profiles},
        **{command.id: command.text.rstrip(".") for command in commands()},
    }


def default(profiles: ProfileSet) -> list[str]:
    return _with_shells(_TOOLS, [shell_button(p.name) for p in profiles.profiles])


def load(profiles: ProfileSet) -> list[str]:
    """The chosen buttons. Some may be for shells that are not installed now."""
    hidden = settings.get(settings.HIDDEN_SHELLS, [])
    chosen = [button for button in settings.get(SETTING, []) if isinstance(button, str)]
    if not chosen:
        # Before there was a choice of buttons, the shells already had an order.
        order = [name for name in settings.get(settings.SHELL_ORDER, []) if name not in hidden]
        chosen = [*map(shell_button, order), *_TOOLS]
    # Shells installed since then show up by themselves.
    shown = [shell_button(p.name) for p in profiles.profiles if p.name not in hidden]
    return _with_shells(chosen, [button for button in shown if button not in chosen])


def to_settings(buttons: list[str], profiles: ProfileSet) -> dict[str, list[str]]:
    names = [profile.name for profile in profiles.profiles]
    # Keep the choices for shells that are missing just now.
    names += (n for n in settings.get(settings.HIDDEN_SHELLS, []) if n not in names)
    return {
        SETTING: buttons or [SPACE],  # An empty list would stand for the default.
        settings.HIDDEN_SHELLS: [n for n in names if shell_button(n) not in buttons],
    }


def _with_shells(buttons: Iterable[str], added: list[str]) -> list[str]:
    """The buttons and these, which go after the last one for a shell."""
    buttons = list(buttons)
    shells = (n for n, button in enumerate(buttons, 1) if shell_of(button) is not None)
    end = max(shells, default=0)
    return [*buttons[:end], *added, *buttons[end:]]
