"""The user's choices, in data/settings.json."""

from __future__ import annotations

from contextlib import suppress
from typing import Any

from roomterm import paths
from roomterm.json_files import read_json, set_aside, write_json

DEFAULT_SHELL = "default_shell"  # Profile name.
NEW_TAB_USES_DEFAULT = "new_tab_uses_default_shell"  # Not that of the current pane.
INITIAL_FOLDER = "initial_folder"  # Where new panes start. Empty for the home directory.
OPEN_FOLDER_IN = "open_folder_in"  # One of `open_request.PLACES`.
SHELL_ORDER = "shell_order"  # In the toolbar, before `toolbar.SETTING` replaced it.
HIDDEN_SHELLS = "hidden_shells"  # Names of profiles without a toolbar button.
# Also when Claude Code is not working.
CONFIRM_RESTART = "always_confirm_restart"
CONFIRM_QUIT = "always_confirm_quit"
CONFIRM_CLOSE = "always_confirm_closing_windows"
# These two have no effect without the one above.
CONFIRM_CLOSE_ONLY_SEVERAL = "confirm_closing_only_several_panes"
CONFIRM_CLOSE_DETACHED = "confirm_closing_detached_windows"
RESTORE_CLAUDE_INPUT = "restore_claude_input"  # With the panes; see `claude_input`.
TAB_LIST_WIDTH = "tab_list_width"  # In pixels, as last dragged.


def _read() -> dict[str, Any]:
    """Raises OSError if there are settings that cannot be read."""
    try:
        data = read_json(paths.SETTINGS_FILE)
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        return {}
    except ValueError:
        pass
    set_aside(paths.SETTINGS_FILE)
    return {}


def get[T](key: str, default: T) -> T:
    """The saved value, or `default` if there is none of the same type."""
    with suppress(OSError):
        value = _read().get(key)
        if isinstance(value, type(default)):
            return value
    return default


def update(values: dict[str, Any]) -> None:
    """Save `values`, keeping the other settings. Raises OSError on failure."""
    write_json(paths.SETTINGS_FILE, {**_read(), **values})
