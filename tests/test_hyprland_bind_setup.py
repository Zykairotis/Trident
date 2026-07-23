#!/usr/bin/env python3
"""Runnable conflict-safe Hyprland setup check."""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from scripts.configure_hyprland import configure, scan_binds

with tempfile.TemporaryDirectory() as directory:
    home = Path(directory)
    hypr = home / ".config/hypr"
    install = home / ".config/trident"
    hypr.mkdir(parents=True)
    (hypr / "keys.conf").write_text("bind = SHIFT SUPER, A, exec, keep-user-bind\n")
    root = hypr / "hyprland.conf"
    root.write_text("source = ./keys.conf\n")
    config = install / "config/config.json"
    config.parent.mkdir(parents=True)
    config.write_text("{}")
    trident = install / "config/hypr/trident.conf"

    chosen, conflicts = configure(root, trident, config, home)
    assert chosen == ("SUPER SHIFT", "D")
    assert conflicts == [(hypr / "keys.conf", 1)]
    assert json.loads(config.read_text())["suffix_agent_deck"] == "D"
    assert root.read_text().count("source = ") == 2
    configure(root, trident, config, home)
    assert root.read_text().count(str(trident)) == 1
    assert ("SUPER SHIFT", "A") in scan_binds(root, home, {trident})

print("Hyprland bind setup self-check passed")
