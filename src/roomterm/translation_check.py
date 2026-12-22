"""Check the translation files against the strings in the code.

    python -m roomterm.translation_check                   # check every language
    python -m roomterm.translation_check --missing [CODE]  # missing entries as JSON

Only string literals passed to `tr` are found, so pass the literal itself, not
an f-string or a variable.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

from roomterm.i18n import DOCK_TEXTS, TRANSLATIONS_DIR, read_translation

_FIELD = re.compile(r"\{(\w*)[^{}]*\}")


def source_strings() -> set[str]:
    found = set(DOCK_TEXTS)
    for path in Path(__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "tr":
                found.update(a.value for a in node.args if isinstance(a, ast.Constant))
    return found


def problems() -> list[str]:
    sources = source_strings()
    found = []
    for path in sorted(TRANSLATIONS_DIR.glob("*.json")):
        try:
            strings = read_translation(path.stem)
        except (OSError, ValueError) as error:
            found.append(f"{path.name}: cannot read ({error})")
            continue
        found += [f"{path.name}: missing {t!r}" for t in sorted(sources - set(strings))]
        found += [f"{path.name}: unused {t!r}" for t in sorted(set(strings) - sources)]
        found += [
            f"{path.name}: fields of {t!r} differ in the translation"
            for t in sorted(sources & set(strings))
            if sorted(_FIELD.findall(t)) != sorted(_FIELD.findall(strings[t]))
        ]
    return found


def main() -> int:
    if "--missing" in sys.argv:
        code = next((a for a in sys.argv[1:] if not a.startswith("-")), "ja")
        exists = (TRANSLATIONS_DIR / f"{code}.json").exists()
        have = read_translation(code) if exists else {}
        missing = {text: "" for text in sorted(source_strings() - set(have))}
        # Plain ASCII when piped on a console that is not UTF-8.
        print(json.dumps(missing, indent=2))
        return 0
    found = problems()
    for line in found:
        print("NG", ascii(line))
    print("translations OK" if not found else f"{len(found)} translation problem(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
