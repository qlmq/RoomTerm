"""Translations.

The app is written in English; `tr(text)` returns the translation of an English
source string from the chosen language's JSON file, `translations/<code>.json`
(`{"_language": "<native name>", "<English>": "<translation>"}`), or the text
itself when there is none. Strings with values are translated as templates first
and filled in afterwards: `tr("{count} tabs").format(count=n)`.

English is the default. The language is chosen in the settings window and
applies from the next start. `python -m roomterm.translation_check` reports
strings a translation lacks and entries no longer used.
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QTranslator

from roomterm import settings

TRANSLATIONS_DIR = Path(__file__).with_name("translations")
DEFAULT_LANGUAGE = "en"
LANGUAGE_KEY = "_language"
LANGUAGE_SETTING = "language"

# Texts of the docking library, which looks them up through Qt.
DOCK_TEXTS = (
    "Detach", "Close", "Close Others", "Close Tab", "Close Active Tab",
    "Detach Group", "Close Group", "Close Other Groups", "List All Tabs",
)  # fmt: skip

_strings: dict[str, str] = {}


def tr(text: str) -> str:
    return _strings.get(text, text)


def languages() -> dict[str, str]:
    """Language code -> native name, English first."""
    found = {DEFAULT_LANGUAGE: "English"}
    for path in sorted(TRANSLATIONS_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            found[path.stem] = str(data.get(LANGUAGE_KEY) or path.stem)
        except (OSError, ValueError, AttributeError):
            continue
    return found


def read_translation(code: str) -> dict[str, str]:
    data = json.loads((TRANSLATIONS_DIR / f"{code}.json").read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return {k: v for k, v in data.items() if k != LANGUAGE_KEY and isinstance(v, str) and v}


def load(code: str) -> str | None:
    """Use language `code`. Returns a problem description if it cannot be read;
    the app then stays in English."""
    global _strings
    _strings = {}
    if code == DEFAULT_LANGUAGE:
        return None
    try:
        _strings = read_translation(code)
    except (OSError, ValueError) as error:
        return f"{code}: {error}"
    app = QCoreApplication.instance()
    app.installTranslator(_DockTranslator(app))
    # Qt's own texts, such as message box buttons.
    qt = QTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if qt.load(f"qtbase_{code}", folder):
        app.installTranslator(qt)
    return None


def saved_language() -> str:
    return settings.get(LANGUAGE_SETTING, DEFAULT_LANGUAGE)


class _DockTranslator(QTranslator):
    """Feeds the docking library's texts from the same JSON file."""

    def translate(self, context, text, _disambiguation=None, _n=-1) -> str | None:
        return _strings.get(text) if context and context.startswith("ads::") else None

    def isEmpty(self) -> bool:
        return False
