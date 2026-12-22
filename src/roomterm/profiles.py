"""Shell profiles: what to launch in a pane."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path

from roomterm import paths, settings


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
        path = Path(os.path.expandvars(self.cwd)).expanduser()
        return str(path if path.is_dir() else Path.home())


@dataclass(frozen=True)
class ProfileSet:
    profiles: list[ShellProfile]
    default: ShellProfile

    def find(self, name: str) -> ShellProfile:
        """The named profile, or the default if it no longer exists."""
        return next((p for p in self.profiles if p.name == name), self.default)

    def in_chosen_order(self) -> ProfileSet:
        """The same profiles in the order from the settings."""
        order = settings.get(settings.SHELL_ORDER, [])

        def position(profile: ShellProfile) -> int:
            return order.index(profile.name) if profile.name in order else len(order)

        return replace(self, profiles=sorted(self.profiles, key=position))


def load_profiles() -> ProfileSet:
    """The shells found on this computer plus the user's own from data/profiles.json.

    A profile of the user's replaces a found one of the same name.
    """
    from roomterm.shells import installed_shells

    profiles = {profile.name: profile for profile in installed_shells()}
    default = settings.get(settings.DEFAULT_SHELL, "")
    if paths.USER_PROFILES_FILE.is_file():
        # utf-8-sig: Windows PowerShell and older editors write a BOM.
        data = json.loads(paths.USER_PROFILES_FILE.read_text(encoding="utf-8-sig"))
        for item in data["profiles"]:
            profile = ShellProfile(**item)
            profiles[profile.name] = profile
        default = default or data.get("default", "")
    if not profiles:
        raise ValueError("no shells found")
    first = next(iter(profiles.values()))
    found = ProfileSet(list(profiles.values()), profiles.get(default, first))
    return found.in_chosen_order()
