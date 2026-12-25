"""Shell profiles: what to launch in a pane."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from roomterm import paths, settings
from roomterm.json_files import read_json


@dataclass(frozen=True)
class ShellProfile:
    name: str
    command: list[str]
    cwd: str = "~"
    env: dict[str, str] = field(default_factory=dict)
    icon: str = ""

    @property
    def working_directory(self) -> str:
        """Start directory, or the home directory if the configured one is missing."""
        path = Path(self.cwd or "~")  # As it is first: a folder can really be called %TEMP%.
        if not path.is_dir():
            path = Path(os.path.expandvars(path)).expanduser()
        return str(path if path.is_dir() else Path.home())


@dataclass(frozen=True)
class ProfileSet:
    profiles: list[ShellProfile]
    default: ShellProfile

    def find(self, name: str) -> ShellProfile:
        """The named profile, or the default if it no longer exists."""
        return next((p for p in self.profiles if p.name == name), self.default)


def load_profiles() -> ProfileSet:
    """The shells found on this computer plus the user's own from data/profiles.json.

    A profile of the user's replaces a found one of the same name.
    """
    from roomterm.shells import installed_shells

    profiles = {profile.name: profile for profile in installed_shells()}
    default = settings.get(settings.DEFAULT_SHELL, "")
    if paths.USER_PROFILES_FILE.is_file():
        data = read_json(paths.USER_PROFILES_FILE)
        for item in data["profiles"]:
            profile = ShellProfile(**item)
            if not (isinstance(profile.command, list) and profile.command):
                raise ValueError(f'"command" of {profile.name} is not a list like ["cmd.exe"]')
            profiles[profile.name] = profile
        default = default or data.get("default", "")
    if not profiles:
        raise ValueError("no shells found")
    first = next(iter(profiles.values()))
    return ProfileSet(list(profiles.values()), profiles.get(default, first))
