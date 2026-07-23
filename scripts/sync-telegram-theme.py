#!/usr/bin/env python3
"""Hot-sync Trident's live Material palette into Telegram Desktop."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path


HOME = Path.home()
CSS_PATH = HOME / ".config/trident/styles/colors.css"
THEME_DIR = HOME / ".local/share/telegram-themes"
PALETTE_SOURCE = THEME_DIR / "Trident-Glass.colors.tdesktop-theme"
THEME_OUTPUT = THEME_DIR / "Trident-Glass.tdesktop-theme"


def rgb(value: str) -> tuple[int, int, int]:
    value = value.strip().lstrip("#")
    if len(value) != 6:
        raise ValueError(f"Expected #rrggbb, got {value!r}")
    return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))


def color(value: tuple[int, int, int]) -> str:
    return "#" + "".join(f"{max(0, min(255, channel)):02x}" for channel in value)


def mix(left: str, right: str, right_weight: float) -> str:
    a, b = rgb(left), rgb(right)
    return color(tuple(round(x * (1 - right_weight) + y * right_weight) for x, y in zip(a, b)))


def read_palette() -> dict[str, str]:
    content = CSS_PATH.read_text(encoding="utf-8")
    values = {
        name: value.lower()
        for name, value in re.findall(
            r"--([a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;",
            content,
        )
    }
    required = {"background", "foreground", "primary", "secondary", "tertiary", "surface", "surface-bright", "outline", "error"}
    missing = required - values.keys()
    if missing:
        raise RuntimeError(f"Missing Trident colors: {', '.join(sorted(missing))}")
    return values


def render_palette(values: dict[str, str]) -> str:
    source = PALETTE_SOURCE.read_text(encoding="utf-8")
    surface = values["surface"]
    bright = values["surface-bright"]
    foreground = values["foreground"]
    primary = values["primary"]
    secondary = values["secondary"]
    tertiary = values["tertiary"]
    outline = values["outline"]
    error = values["error"]
    green = values.get("green", "#95d5a7")
    yellow = values.get("yellow", "#b8cf84")
    magenta = values.get("magenta", tertiary)

    replacements = {
        # Glass surfaces.
        "#11191b": surface,
        "#0e1415": values["background"],
        "#080d0e": mix(surface, "#000000", 0.34),
        "#101719": mix(surface, "#000000", 0.14),
        "#1b2729": mix(surface, bright, 0.32),
        "#1b272a": mix(surface, bright, 0.35),
        "#193238": mix(surface, primary, 0.20),
        "#243235": mix(surface, bright, 0.48),
        "#263639": mix(surface, bright, 0.58),
        "#2a383a": mix(surface, bright, 0.68),
        "#2d4043": mix(surface, bright, 0.76),
        "#28373a": mix(surface, bright, 0.64),
        # Text hierarchy.
        "#dee4e4": foreground,
        "#e6eeee": mix(foreground, "#ffffff", 0.16),
        "#f0f6f6": mix(foreground, "#ffffff", 0.38),
        "#94a3a5": mix(outline, foreground, 0.30),
        "#aab7b9": mix(outline, foreground, 0.55),
        "#aebabc": mix(outline, foreground, 0.62),
        "#91a0a2": mix(outline, foreground, 0.25),
        "#91aeb2": secondary,
        "#607073": mix(surface, outline, 0.70),
        "#465356": mix(surface, outline, 0.48),
        "#536164": mix(surface, outline, 0.58),
        # Primary/accent ramps.
        "#81d3df": primary,
        "#4f9fa9": mix(surface, primary, 0.62),
        "#61b8c2": mix(surface, primary, 0.74),
        "#68bec8": mix(surface, primary, 0.78),
        "#72c8d1": mix(primary, foreground, 0.14),
        "#9ce3ea": mix(primary, foreground, 0.28),
        "#d5f7fa": mix(primary, foreground, 0.72),
        "#315f66": mix(surface, primary, 0.38),
        "#497f86": mix(surface, primary, 0.48),
        "#5baeb7": mix(surface, primary, 0.68),
        "#448d96": mix(surface, primary, 0.54),
        "#83c5cc": mix(primary, secondary, 0.38),
        "#c8eef1": mix(primary, foreground, 0.66),
        "#b1cbcf": secondary,
        "#6d83b5": mix(surface, tertiary, 0.52),
        # Semantic colors.
        "#ff5945": error,
        "#ff8b7d": mix(error, foreground, 0.28),
        "#e26d63": mix(surface, error, 0.78),
        "#95d5a7": green,
        "#72c587": mix(surface, green, 0.78),
        "#aae1b8": mix(green, foreground, 0.30),
        "#b8cf84": yellow,
        "#9eb565": mix(surface, yellow, 0.78),
        "#c5db92": mix(yellow, foreground, 0.24),
        "#e4b7f3": magenta,
    }

    pattern = re.compile("|".join(re.escape(key) for key in sorted(replacements, key=len, reverse=True)), re.IGNORECASE)
    rendered = pattern.sub(lambda match: replacements[match.group(0).lower()], source)
    return re.sub(
        r"// Generated from the active Trident Material palette on .*\.",
        "// Generated dynamically from Trident's live Material palette.",
        rendered,
    )


def render_background(values: dict[str, str], directory: Path) -> Path:
    surface = values["surface"]
    background = values["background"]
    primary = values["primary"]
    tertiary = values["tertiary"]
    dark = mix(background, "#000000", 0.36)
    svg = directory / "background.svg"
    image = directory / "background.jpg"
    svg.write_text(
        f'''<svg xmlns="http://www.w3.org/2000/svg" width="2560" height="1440" viewBox="0 0 2560 1440">
<defs>
  <linearGradient id="base" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{mix(surface, primary, 0.08)}"/>
    <stop offset="0.52" stop-color="{background}"/>
    <stop offset="1" stop-color="{dark}"/>
  </linearGradient>
  <radialGradient id="primary" cx="82%" cy="10%" r="72%">
    <stop offset="0" stop-color="{primary}" stop-opacity="0.16"/>
    <stop offset="0.45" stop-color="{mix(surface, primary, 0.42)}" stop-opacity="0.07"/>
    <stop offset="1" stop-color="{surface}" stop-opacity="0"/>
  </radialGradient>
  <radialGradient id="tertiary" cx="8%" cy="92%" r="65%">
    <stop offset="0" stop-color="{tertiary}" stop-opacity="0.10"/>
    <stop offset="1" stop-color="{surface}" stop-opacity="0"/>
  </radialGradient>
</defs>
<rect width="2560" height="1440" fill="url(#base)"/>
<rect width="2560" height="1440" fill="url(#primary)"/>
<rect width="2560" height="1440" fill="url(#tertiary)"/>
</svg>''',
        encoding="utf-8",
    )
    subprocess.run(
        ["magick", str(svg), "-strip", "-quality", "92", str(image)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return image


def main() -> None:
    values = read_palette()
    THEME_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".trident-telegram-", dir=THEME_DIR) as temporary:
        directory = Path(temporary)
        palette = directory / "colors.tdesktop-theme"
        palette.write_text(render_palette(values), encoding="utf-8")
        background = render_background(values, directory)
        archive = directory / "Trident-Glass.tdesktop-theme"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as output:
            output.write(palette, "colors.tdesktop-theme")
            output.write(background, "background.jpg")
        os.chmod(archive, 0o644)
        os.replace(archive, THEME_OUTPUT)


if __name__ == "__main__":
    main()
