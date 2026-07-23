#!/usr/bin/env python3
"""Generate the Obsidian Trident Glass theme from Trident's live palette."""

from __future__ import annotations

import json
import re
from pathlib import Path


HOME = Path.home()
PALETTE = HOME / ".config/trident/styles/colors.css"
TEMPLATE = HOME / ".config/trident/config/obsidian/trident-glass.css.template"
VAULT = HOME / "Documents/Obsidian/_V-A-U-L-T_"
OBSIDIAN = VAULT / ".obsidian"
THEME_DIR = OBSIDIAN / "themes/Trident Glass"
THEME_CSS = THEME_DIR / "theme.css"
MANIFEST = THEME_DIR / "manifest.json"
APPEARANCE = OBSIDIAN / "appearance.json"


def read_palette() -> dict[str, str]:
    values = {
        name: value.lower()
        for name, value in re.findall(
            r"--([a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;",
            PALETTE.read_text(encoding="utf-8"),
        )
    }
    required = {
        "background", "foreground", "primary", "secondary", "tertiary",
        "surface", "surface-bright", "outline", "error",
    }
    missing = required - values.keys()
    if missing:
        raise RuntimeError(f"Missing Trident colors: {', '.join(sorted(missing))}")
    return values


def rgb(value: str) -> str:
    value = value.lstrip("#")
    return ", ".join(str(int(value[index:index + 2], 16)) for index in (0, 2, 4))


def render(values: dict[str, str]) -> str:
    content = TEMPLATE.read_text(encoding="utf-8")
    for name, value in values.items():
        token = name.upper().replace("-", "_")
        content = content.replace(f"@@{token}@@", value)
        content = content.replace(f"@@{token}_RGB@@", rgb(value))
    return content


def enable_theme(values: dict[str, str]) -> None:
    settings = {}
    if APPEARANCE.exists():
        settings = json.loads(APPEARANCE.read_text(encoding="utf-8"))
    settings.update({
        "cssTheme": "Trident Glass",
        "accentColor": values["primary"],
        "theme": "obsidian",
    })
    APPEARANCE.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    values = read_palette()
    THEME_DIR.mkdir(parents=True, exist_ok=True)
    THEME_CSS.write_text(render(values), encoding="utf-8")
    MANIFEST.write_text(
        json.dumps(
            {
                "name": "Trident Glass",
                "version": "1.0.0",
                "minAppVersion": "1.6.0",
                "author": "Trident",
                "authorUrl": "https://github.com/Trident-Community",
            },
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    enable_theme(values)


if __name__ == "__main__":
    main()
