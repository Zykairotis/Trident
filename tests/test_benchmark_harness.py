#!/usr/bin/env python3
"""Unit tests for the Trident shortcut benchmark harness."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from benchmarks.trident_bench import (
    Shortcut,
    classify_live_binds,
    classify_trident_bind,
    frame_intervals,
    key_events,
    percentile,
)


def trident_bind(modmask: int, key: str, expression: str) -> dict:
    return {
        "modmask": modmask,
        "key": key,
        "submap": "",
        "release": False,
        "dispatcher": "exec",
        "arg": f"fabric-cli exec trident '{expression}'",
    }


class ClassificationTests(unittest.TestCase):
    def test_open_notch(self):
        item = classify_trident_bind(
            trident_bind(64, "D", 'notch.open_notch("dashboard")')
        )
        self.assertIsNotNone(item)
        self.assertEqual(item.target, "dashboard")
        self.assertEqual(item.category, "ui")
        self.assertEqual(item.label, "SUPER+D")

    def test_agent_deck(self):
        item = classify_trident_bind(
            trident_bind(65, "A", "bar.agent_session_lane.toggle_popover()")
        )
        self.assertEqual(item.target, "agent-deck")
        self.assertEqual(item.label, "SUPER+SHIFT+A")

    def test_stateful_bind_is_not_measurable(self):
        item = classify_trident_bind(
            trident_bind(
                65,
                "COMMA",
                "notch.dashboard.wallpapers.set_random_wallpaper(None, external=True)",
            )
        )
        self.assertEqual(item.category, "stateful")
        self.assertIsNone(item.target)

    def test_exact_live_collision_is_blocked(self):
        binds = [
            {
                "modmask": 64,
                "key": "M",
                "submap": "",
                "release": False,
                "dispatcher": "exit",
                "arg": "",
            },
            trident_bind(64, "M", 'notch.open_notch("mixer")'),
        ]
        item = classify_live_binds(binds)[0]
        self.assertEqual(item.category, "conflict")
        self.assertIsNone(item.target)
        self.assertIn("exit", item.skip_reason)

    def test_release_bind_does_not_conflict_with_press_bind(self):
        binds = [
            {
                "modmask": 64,
                "key": "D",
                "submap": "",
                "release": True,
                "dispatcher": "exec",
                "arg": "notify-send release",
            },
            trident_bind(64, "D", 'notch.open_notch("dashboard")'),
        ]
        item = classify_live_binds(binds)[0]
        self.assertEqual(item.category, "ui")
        self.assertEqual(item.target, "dashboard")


class InputTests(unittest.TestCase):
    def test_super_d_events(self):
        item = Shortcut("Dashboard", 64, "D", "", "ui", "dashboard")
        self.assertEqual(key_events(item), ["125:1", "32:1", "32:0", "125:0"])

    def test_super_shift_a_events(self):
        item = Shortcut("Agent Deck", 65, "A", "", "ui", "agent-deck")
        self.assertEqual(
            key_events(item),
            ["42:1", "125:1", "30:1", "30:0", "125:0", "42:0"],
        )


class StatisticsTests(unittest.TestCase):
    def test_percentile(self):
        self.assertEqual(percentile([1, 2, 3, 4], 50), 2.5)
        self.assertAlmostEqual(percentile([1, 2, 3, 4], 95), 3.85)

    def test_frame_sources_are_not_cross_mixed(self):
        data = {
            "frames_us": [
                {"source": "notch", "at_us": 1000},
                {"source": "notch", "at_us": 8000},
                {"source": "notch", "at_us": 15000},
                {"source": "bar", "at_us": 2000},
                {"source": "bar", "at_us": 9000},
            ]
        }
        self.assertEqual(frame_intervals(data), [7.0, 7.0, 7.0])


if __name__ == "__main__":
    unittest.main()
