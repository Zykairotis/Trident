#!/usr/bin/env python3
"""Generate KDE/Qt color schemes for Dolphin from Trident's live palette."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path


HOME = Path.home()
CSS = HOME / ".config/trident/styles/colors.css"
KDE_SCHEME = HOME / ".local/share/color-schemes/TridentDynamic.colors"
QT6_SCHEME = HOME / ".config/qt6ct/colors/TridentDynamic.conf"
KVANTUM_DIR = HOME / ".config/Kvantum/wallbash"
KVANTUM_SVG_TEMPLATE = KVANTUM_DIR / "wallbash.svg.template"
KVANTUM_CONFIG_TEMPLATE = KVANTUM_DIR / "wallbash.kvconfig.template"
DOLPHIN_QSS_TEMPLATE = HOME / ".config/dolphin/trident.qss"
DOLPHIN_QSS = HOME / ".config/dolphin/trident-generated.qss"


def rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))


def csv(value: str) -> str:
    return ",".join(str(channel) for channel in rgb(value))


def argb(value: str, alpha: str = "ff") -> str:
    return f"#{alpha}{value.lstrip('#')}"


def mix(left: str, right: str, right_weight: float) -> str:
    a, b = rgb(left), rgb(right)
    channels = (round(x * (1 - right_weight) + y * right_weight) for x, y in zip(a, b))
    return "#" + "".join(f"{channel:02x}" for channel in channels)


def palette() -> dict[str, str]:
    values = {
        name: value.lower()
        for name, value in re.findall(
            r"--([a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;",
            CSS.read_text(encoding="utf-8"),
        )
    }
    required = {"surface", "surface-bright", "foreground", "primary", "secondary", "tertiary", "outline", "error"}
    missing = required - values.keys()
    if missing:
        raise RuntimeError(f"Missing Trident colors: {', '.join(sorted(missing))}")
    return values


def write_kde(values: dict[str, str]) -> None:
    surface = values["surface"]
    bright = values["surface-bright"]
    foreground = values["foreground"]
    primary = values["primary"]
    secondary = values["secondary"]
    tertiary = values["tertiary"]
    outline = values["outline"]
    error = values["error"]
    positive = values.get("green", "#95d5a7")
    neutral = values.get("yellow", "#b8cf84")
    window_alt = mix(surface, bright, 0.22)
    # Dark enough that white labels stay readable under Hyprland's ~0.84 opacity.
    view = mix(surface, "#000000", 0.45)
    view_alt = mix(surface, bright, 0.14)
    button = mix(surface, bright, 0.34)
    hover = mix(surface, primary, 0.24)
    selected = mix(surface, primary, 0.46)
    inactive = mix(outline, foreground, 0.25)

    common = f'''DecorationFocus={csv(primary)}
DecorationHover={csv(mix(primary, foreground, 0.16))}
ForegroundActive={csv(primary)}
ForegroundInactive={csv(inactive)}
ForegroundLink={csv(primary)}
ForegroundNegative={csv(error)}
ForegroundNeutral={csv(neutral)}
ForegroundNormal={csv(foreground)}
ForegroundPositive={csv(positive)}
ForegroundVisited={csv(tertiary)}'''
    content = f'''[General]
Name=Trident Dynamic
ColorScheme=TridentDynamic
shadeSortColumn=true

[KDE]
contrast=4

[Colors:Window]
BackgroundAlternate={csv(window_alt)}
BackgroundNormal={csv(surface)}
{common}

[Colors:View]
BackgroundAlternate={csv(view_alt)}
BackgroundNormal={csv(view)}
{common}

[Colors:Button]
BackgroundAlternate={csv(hover)}
BackgroundNormal={csv(button)}
{common}

[Colors:Selection]
BackgroundAlternate={csv(mix(selected, bright, 0.20))}
BackgroundNormal={csv(selected)}
{common}

[Colors:Tooltip]
BackgroundAlternate={csv(window_alt)}
BackgroundNormal={csv(mix(surface, bright, 0.42))}
{common}

[Colors:Complementary]
BackgroundAlternate={csv(window_alt)}
BackgroundNormal={csv(mix(surface, bright, 0.28))}
{common}

[Colors:Header]
BackgroundAlternate={csv(window_alt)}
BackgroundNormal={csv(mix(surface, bright, 0.18))}
{common}

[Colors:Header][Inactive]
BackgroundAlternate={csv(surface)}
BackgroundNormal={csv(window_alt)}
{common}

[ColorEffects:Disabled]
Color={csv(outline)}
ColorAmount=0
ColorEffect=0
ContrastAmount=0.45
ContrastEffect=1
IntensityAmount=0.08
IntensityEffect=2

[ColorEffects:Inactive]
ChangeSelectionColor=true
Color={csv(outline)}
ColorAmount=0.04
ColorEffect=2
ContrastAmount=0.08
ContrastEffect=2
Enable=false
IntensityAmount=0
IntensityEffect=0

[WM]
activeBackground={csv(surface)}
activeBlend={csv(primary)}
activeForeground={csv(foreground)}
inactiveBackground={csv(surface)}
inactiveBlend={csv(outline)}
inactiveForeground={csv(inactive)}
'''
    KDE_SCHEME.parent.mkdir(parents=True, exist_ok=True)
    KDE_SCHEME.write_text(content, encoding="utf-8")

    # plasma-apply-colorscheme copies every Colors:* section into kdeglobals.
    # Temporarily change the selected name so updates to the same dynamic
    # scheme are not skipped as "already applied".
    subprocess.run(
        ["kwriteconfig6", "--file", "kdeglobals", "--group", "General", "--key", "ColorScheme", "_TridentRefresh"],
        check=True,
    )
    subprocess.run(
        ["plasma-apply-colorscheme", str(KDE_SCHEME)],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    # Dolphin's KItemList canvas reads this KDE 6 selector separately from
    # the standard General/ColorScheme key.
    subprocess.run(
        ["kwriteconfig6", "--file", "kdeglobals", "--group", "UiSettings", "--key", "ColorScheme", "TridentDynamic"],
        check=True,
    )


def write_qt6ct(values: dict[str, str]) -> None:
    surface = values["surface"]
    bright = values["surface-bright"]
    foreground = values["foreground"]
    primary = values["primary"]
    tertiary = values["tertiary"]
    outline = values["outline"]
    error = values["error"]
    # Match Colors:View darkness so QSS palette(base) and qt6ct agree.
    base = mix(surface, "#000000", 0.45)
    button = mix(surface, bright, 0.34)
    selected = mix(surface, primary, 0.46)
    alternate = mix(surface, bright, 0.14)
    disabled = mix(outline, foreground, 0.18)
    tooltip = mix(surface, bright, 0.42)

    active = [
        foreground, button, mix(button, "#ffffff", 0.15), mix(button, bright, 0.55),
        mix(surface, "#000000", 0.28), mix(surface, bright, 0.48), foreground, "#ffffff",
        foreground, base, surface, "#000000", selected, foreground, primary, tertiary,
        alternate, tooltip, foreground, mix(outline, foreground, 0.28), primary,
    ]
    disabled_group = [disabled if index in {0, 6, 8, 13, 14, 15, 18, 19, 20} else item for index, item in enumerate(active)]
    inactive = active.copy()
    QT6_SCHEME.parent.mkdir(parents=True, exist_ok=True)
    QT6_SCHEME.write_text(
        "[ColorScheme]\n"
        + "active_colors=" + ", ".join(argb(item) for item in active) + "\n"
        + "disabled_colors=" + ", ".join(argb(item) for item in disabled_group) + "\n"
        + "inactive_colors=" + ", ".join(argb(item) for item in inactive) + "\n",
        encoding="utf-8",
    )


def write_kvantum(values: dict[str, str]) -> None:
    """Recolor HyDE's Wallbash Kvantum engine from the Trident palette."""
    surface = values["surface"]
    background = values.get("background", surface)
    bright = values["surface-bright"]
    foreground = values["foreground"]
    primary = values["primary"]
    tertiary = values["tertiary"]
    outline = values["outline"]
    error = values["error"]
    replacements = {
        "#1e1e2e": surface,
        "#181825": mix(background, "#000000", 0.08),
        "#313244": mix(surface, bright, 0.34),
        "#45475a": mix(surface, bright, 0.66),
        "#585b70": mix(outline, foreground, 0.12),
        "#f5e0dc": primary,
        "#cdd6f4": foreground,
        "#89b4fa": tertiary,
        "#cba6f7": values.get("magenta", tertiary),
        "#f38ba8": error,
    }
    pattern = re.compile("|".join(re.escape(item) for item in replacements), re.IGNORECASE)
    KVANTUM_DIR.mkdir(parents=True, exist_ok=True)
    for template, output in (
        (KVANTUM_SVG_TEMPLATE, KVANTUM_DIR / "wallbash.svg"),
        (KVANTUM_CONFIG_TEMPLATE, KVANTUM_DIR / "wallbash.kvconfig"),
    ):
        content = template.read_text(encoding="utf-8")
        content = pattern.sub(lambda match: replacements[match.group(0).lower()], content)
        # Hyprland already manages active/inactive opacity. Avoid dimming text
        # and surfaces a second time inside Kvantum.
        content = content.replace("no_inactiveness=false", "no_inactiveness=true")
        content = content.replace("reduce_window_opacity=10", "reduce_window_opacity=0")
        content = content.replace("translucent_windows=false", "translucent_windows=true")
        content = content.replace("\nblurring=false", "\nblurring=true")
        if output.name.endswith(".kvconfig"):
            # HyDE's original Wallbash uses dark text for toggled item views.
            # On our transparent Dolphin canvas that makes file labels too dim.
            item_view = re.search(r"\[ItemView\](.*?)(?=\n\[RadioButton\])", content, re.DOTALL)
            if item_view:
                block = re.sub(r"\ntext\.(?:normal|focus|press|toggle)\.color=.*", "", item_view.group(0))
                block += (
                    f"\ntext.normal.color={foreground}"
                    f"\ntext.focus.color={foreground}"
                    f"\ntext.press.color={foreground}"
                    f"\ntext.toggle.color={foreground}\n"
                )
                content = content[:item_view.start()] + block + content[item_view.end():]
        output.write_text(content, encoding="utf-8")

    # HyDE uses Wallbash as the active Kvantum engine.
    kvantum = HOME / ".config/Kvantum/kvantum.kvconfig"
    kvantum.write_text("[General]\ntheme=wallbash\n", encoding="utf-8")


def write_dolphin_qss(values: dict[str, str]) -> None:
    """Force Dolphin's custom item canvas to use Trident palette roles."""
    foreground = values["foreground"]
    primary = values["primary"]
    surface = values["surface"]
    bright = values["surface-bright"]
    outline = values["outline"]
    structural = DOLPHIN_QSS_TEMPLATE.read_text(encoding="utf-8")
    explicit = f'''/* Generated from Trident; do not edit this file directly. */
QWidget {{ color: {foreground}; }}
QAbstractItemView, QTreeView, QListView, KFilePlacesView,
KItemListView, QGraphicsView {{
    color: {foreground};
    selection-color: {foreground};
    selection-background-color: {mix(surface, primary, 0.46)};
}}
QToolTip {{
    color: {foreground};
    background-color: {mix(surface, bright, 0.42)};
    border: 1px solid {mix(surface, outline, 0.68)};
}}
'''
    DOLPHIN_QSS.parent.mkdir(parents=True, exist_ok=True)
    DOLPHIN_QSS.write_text(explicit + structural, encoding="utf-8")


def notify_running_apps() -> None:
    subprocess.run(
        [
            "dbus-send", "--session", "--type=signal", "/KGlobalSettings",
            "org.kde.KGlobalSettings.notifyChange", "int32:0", "int32:0",
        ],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Dolphin receives the KDE palette notification, but a stylesheet passed
    # on its command line is otherwise cached for the life of the process.
    # Replace that cached application stylesheet over Dolphin's exported Qt
    # D-Bus interface so open windows update without being restarted.
    try:
        services = subprocess.run(
            ["qdbus6"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        return

    stylesheet = DOLPHIN_QSS.read_text(encoding="utf-8")
    for service in (
        item.strip()
        for item in services
        if item.strip().startswith("org.kde.dolphin-")
    ):
        subprocess.run(
            [
                "qdbus6",
                service,
                "/MainApplication",
                "org.qtproject.Qt.QApplication.setStyleSheet",
                stylesheet,
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def main() -> None:
    values = palette()
    write_kde(values)
    write_qt6ct(values)
    write_kvantum(values)
    write_dolphin_qss(values)
    # Leave Colors:View.BackgroundNormal as the solid dark from write_kde.
    # Full transparent (#00000000) made white labels unreadable on bright wallpaper.
    # KDE schemes don't reliably honor ARGB alpha; glass comes from Hyprland opacity.
    notify_running_apps()


if __name__ == "__main__":
    main()
