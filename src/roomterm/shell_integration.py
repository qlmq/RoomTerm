"""Has the shells tell their current folder, by an invisible sequence in the prompt.

It is the one Windows Terminal uses, `ESC ] 9 ; 9 ; <path> ESC \\`, handled by
TerminalWidget. The shells are only started differently: none of their files change.
"""

from __future__ import annotations

import os
import re
from dataclasses import replace
from pathlib import PureWindowsPath

from roomterm.profiles import ShellProfile

# The user's own prompt comes first, so that it still sees the last command's result.
_POWERSHELL = (
    "$global:__roomterm_prompt = $function:prompt; "
    "function global:prompt { "
    "$text = & $global:__roomterm_prompt; "
    "$path = $executionContext.SessionState.Path.CurrentFileSystemLocation.ProviderPath; "
    "[char]27 + ']9;9;' + $path + [char]27 + '\\' + ($text -join '') }"
)
_POWERSHELL_OPTIONS = {"-nologo", "-noprofile", "-noexit", "-login", "-mta", "-sta"}
_CMD = "$e]9;9;$P$e\\"
_BASH = r"""printf '\e]9;9;%s\e\\' "$(pwd -W 2>/dev/null)" """.strip()


def reporting_folder(profile: ShellProfile) -> ShellProfile:
    """The profile changed to tell the folder, or as it is for shells not known here."""
    program, *options = profile.command
    name = PureWindowsPath(program).stem.lower()
    if name in ("powershell", "pwsh"):
        # Anything else may be a command or script of its own.
        if all(option.lower() in _POWERSHELL_OPTIONS for option in options):
            command = [*profile.command, "-NoExit", "-Command", _POWERSHELL]
            return replace(profile, command=command)
    # If RoomTerm was started from one of its own shells, the variables have it already.
    elif name == "cmd":
        prompt = _variable(profile, "PROMPT") or "$P$G"
        return replace(profile, env={**profile.env, "PROMPT": _CMD + prompt.removeprefix(_CMD)})
    elif name == "bash":
        own = (_variable(profile, "PROMPT_COMMAND") or "").removesuffix(_BASH).rstrip("\n")
        command = f"{own}\n{_BASH}" if own else _BASH
        return replace(profile, env={**profile.env, "PROMPT_COMMAND": command})
    return profile


def _variable(profile: ShellProfile, name: str) -> str | None:
    return profile.env.get(name) or os.environ.get(name)


def reported_folder(path: str) -> str | None:
    """The folder as told by a shell; None unless it is on a drive.

    Any program can print the sequence, and merely looking at a network path would
    connect to the server it names.
    """
    path = path.strip('"')
    return os.path.normpath(path) if re.match(r"[A-Za-z]:[\\/]", path) else None
