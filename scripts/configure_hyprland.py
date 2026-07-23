#!/usr/bin/env python3
"""Install Trident Hyprland source and choose a conflict-free Agent Deck bind."""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
from pathlib import Path

BIND_RE = re.compile(r"^\s*bind[a-z]*\s*=\s*([^,]*),\s*([^,]+),", re.I)
SOURCE_RE = re.compile(r"^\s*source\s*=\s*(.+?)\s*(?:#.*)?$", re.I)
MOD_ORDER = ("SUPER", "CTRL", "ALT", "SHIFT")
FALLBACK_KEYS = ("A", "D", "G", "J")

def normalize_bind(modifiers: str, key: str) -> tuple[str, str]:
    found = {part.upper() for part in re.split(r"[+\s]+", modifiers.strip()) if part}
    ordered = [mod for mod in MOD_ORDER if mod in found]
    ordered.extend(sorted(found.difference(MOD_ORDER)))
    return " ".join(ordered), key.strip().upper()

def _expand_source(value: str, parent: Path, home: Path) -> list[Path]:
    value = value.strip().strip('"\'').replace("$HOME", str(home))
    if value.startswith("~"):
        value = str(home) + value[1:]
    path = Path(value)
    if not path.is_absolute():
        path = parent / path
    matches = [Path(item) for item in glob.glob(str(path))]
    return matches or [path]

def scan_binds(root: Path, home: Path, ignored: set[Path] | None = None):
    ignored = {path.resolve() for path in (ignored or set())}
    seen: set[Path] = set()
    binds: dict[tuple[str, str], list[tuple[Path, int]]] = {}

    def visit(path: Path) -> None:
        path = path.resolve()
        if path in seen or path in ignored or not path.is_file():
            return
        seen.add(path)
        for line_number, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            bind = BIND_RE.match(line)
            if bind:
                binds.setdefault(normalize_bind(*bind.groups()), []).append(
                    (path, line_number)
                )
            source = SOURCE_RE.match(line)
            if source:
                for child in _expand_source(source.group(1), path.parent, home):
                    visit(child)

    visit(root)
    return binds

def ensure_source(hyprland_conf: Path, source_path: Path, home: Path) -> None:
    hyprland_conf.parent.mkdir(parents=True, exist_ok=True)
    text = hyprland_conf.read_text() if hyprland_conf.exists() else ""
    target = source_path.resolve()
    for line in text.splitlines():
        match = SOURCE_RE.match(line)
        if match and target in {
            path.resolve()
            for path in _expand_source(match.group(1), hyprland_conf.parent, home)
        }:
            return
    separator = "" if not text or text.endswith("\n") else "\n"
    with hyprland_conf.open("a") as stream:
        stream.write(f"{separator}\n# Trident\nsource = {source_path}\n")

def configure(hyprland_conf: Path, trident_conf: Path, config_json: Path, home: Path):
    config = json.loads(config_json.read_text()) if config_json.exists() else {}
    desired = normalize_bind(
        str(config.get("prefix_agent_deck", "SUPER SHIFT")),
        str(config.get("suffix_agent_deck", "A")),
    )
    binds = scan_binds(hyprland_conf, home, {trident_conf})
    chosen = desired
    if desired in binds:
        chosen = next(
            (normalize_bind("SUPER SHIFT", key) for key in FALLBACK_KEYS
             if normalize_bind("SUPER SHIFT", key) not in binds),
            None,
        )
        if chosen is None:
            raise RuntimeError("No free Agent Deck fallback bind")
    config["prefix_agent_deck"], config["suffix_agent_deck"] = chosen
    config_json.parent.mkdir(parents=True, exist_ok=True)
    temp = config_json.with_suffix(config_json.suffix + ".tmp")
    temp.write_text(json.dumps(config, indent=4) + "\n")
    os.replace(temp, config_json)
    ensure_source(hyprland_conf, trident_conf, home)
    return chosen, binds.get(desired, [])

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--install-dir", type=Path)
    args = parser.parse_args()
    install_dir = args.install_dir or args.home / ".config" / "trident"
    chosen, conflicts = configure(
        args.home / ".config" / "hypr" / "hyprland.conf",
        install_dir / "config" / "hypr" / "trident.conf",
        install_dir / "config" / "config.json",
        args.home,
    )
    if conflicts:
        locations = ", ".join(f"{path}:{line}" for path, line in conflicts)
        print(f"Agent Deck bind conflict at {locations}; using {' + '.join(chosen)}")
    else:
        print(f"Agent Deck bind: {' + '.join(chosen)}")

if __name__ == "__main__":
    main()
