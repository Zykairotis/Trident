"""In-process timing probe for the Trident shortcut benchmark suite."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable

from gi.repository import GLib


_SAFE_ID = re.compile(r"[^A-Za-z0-9_.-]+")


class BenchmarkProbe:
    """Measure handler entry, UI state changes, and GTK frame intervals."""

    def __init__(self, notch: Any, bar: Any, app: Any):
        self.notch = notch
        self.bar = bar
        self.app = app
        self.active: dict[str, Any] | None = None
        self._clock_handlers: list[tuple[Any, int]] = []
        self._last_frame_us: dict[str, int] = {}
        self._wrapped = False
        self.root = Path(
            os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache"))
        ) / "trident" / "benchmark-probe"
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            self.root.chmod(0o700)
        except OSError:
            pass
        self._connect_signals()
        self._wrap_handlers()

    def _connect_signals(self) -> None:
        objects = (
            (self.notch.stack, "notify::visible-child"),
            (self.notch.stack, "notify::transition-running"),
            (self.notch.notch_revealer, "notify::child-revealed"),
            (self.notch.notch_revealer, "notify::reveal-child"),
            (self.notch.dashboard.stack, "notify::visible-child"),
            (self.notch.dashboard.stack, "notify::transition-running"),
            (self.notch.applet_stack, "notify::visible-child"),
        )
        for obj, signal_name in objects:
            try:
                obj.connect(signal_name, self._on_state_signal)
            except (AttributeError, TypeError):
                pass

        lane = getattr(self.bar, "agent_session_lane", None)
        if lane is not None:
            for obj, signal_name in (
                (getattr(lane, "dropdown", None), "notify::visible"),
                (getattr(lane, "popover_revealer", None), "notify::child-revealed"),
                (getattr(lane, "popover_revealer", None), "notify::reveal-child"),
            ):
                if obj is not None:
                    try:
                        obj.connect(signal_name, self._on_state_signal)
                    except (AttributeError, TypeError):
                        pass

    def _wrap_handlers(self) -> None:
        if self._wrapped:
            return
        self._wrapped = True

        original_open = self.notch.open_notch

        def open_notch(page: str, *args: Any, **kwargs: Any) -> Any:
            self._mark_handler(str(page))
            return original_open(page, *args, **kwargs)

        self.notch.open_notch = open_notch

        lane = getattr(self.bar, "agent_session_lane", None)
        if lane is not None and hasattr(lane, "toggle_popover"):
            original_toggle = lane.toggle_popover

            def toggle_popover(*args: Any, **kwargs: Any) -> Any:
                self._mark_handler("agent-deck")
                return original_toggle(*args, **kwargs)

            lane.toggle_popover = toggle_popover

        if hasattr(self.app, "set_css"):
            original_css = self.app.set_css

            def set_css(*args: Any, **kwargs: Any) -> Any:
                self._mark_handler("css")
                result = original_css(*args, **kwargs)
                self._mark_state("css")
                self._mark_complete("css")
                return result

            self.app.set_css = set_css

    def _path(self, run_id: str) -> Path:
        safe = _SAFE_ID.sub("_", run_id).strip("._") or "benchmark"
        return self.root / f"{safe}.json"

    def arm(self, run_id: str, target: str) -> str:
        self.finish()
        now = time.perf_counter_ns()
        self.active = {
            "run_id": str(run_id),
            "target": str(target),
            "armed_ns": now,
            "handler_ns": None,
            "state_ns": None,
            "animation_done_ns": None,
            "finished_ns": None,
            "events": [{"name": "armed", "at_ns": now}],
            "frames_us": [],
        }
        self._attach_clocks(str(target))
        self._write()
        GLib.idle_add(self._check_state)
        return str(run_id)

    def finish(self, run_id: str | None = None) -> str:
        if not self.active:
            return ""
        if run_id is not None and str(run_id) != self.active["run_id"]:
            return ""
        self.active["finished_ns"] = time.perf_counter_ns()
        self._write()
        path = str(self._path(self.active["run_id"]))
        self._disconnect_clocks()
        self.active = None
        return path

    def _mark_handler(self, target: str) -> None:
        if not self._matches(target) or self.active["handler_ns"] is not None:
            return
        now = time.perf_counter_ns()
        self.active["handler_ns"] = now
        self.active["events"].append({"name": "handler-entry", "at_ns": now})
        self._write()

    def _mark_state(self, target: str) -> None:
        if not self._matches(target) or self.active["state_ns"] is not None:
            return
        now = time.perf_counter_ns()
        self.active["state_ns"] = now
        self.active["events"].append({"name": "target-state", "at_ns": now})
        self._write()

    def _mark_complete(self, target: str) -> None:
        if not self._matches(target) or self.active["animation_done_ns"] is not None:
            return
        now = time.perf_counter_ns()
        self.active["animation_done_ns"] = now
        self.active["events"].append({"name": "animation-complete", "at_ns": now})
        self._write()

    def _matches(self, target: str) -> bool:
        return bool(self.active and self.active["target"] == target)

    def _attach_clocks(self, target: str) -> None:
        widgets: list[tuple[str, Any]]
        if target == "agent-deck":
            lane = getattr(self.bar, "agent_session_lane", None)
            widgets = [
                ("agent-deck", getattr(lane, "dropdown", None)),
                ("bar", self.bar),
            ]
        elif target == "css":
            widgets = [("bar", self.bar)]
        else:
            widgets = [("notch", self.notch)]
        for source, widget in widgets:
            if widget is None:
                continue
            try:
                clock = widget.get_frame_clock()
            except AttributeError:
                clock = None
            if clock is None:
                continue
            try:
                handler_id = clock.connect("update", self._on_frame, source)
            except (AttributeError, TypeError):
                continue
            self._clock_handlers.append((clock, handler_id))

    def _disconnect_clocks(self) -> None:
        for clock, handler_id in self._clock_handlers:
            try:
                clock.disconnect(handler_id)
            except (AttributeError, TypeError):
                pass
        self._clock_handlers.clear()
        self._last_frame_us.clear()

    def _on_frame(self, clock: Any, source: str) -> None:
        if not self.active:
            return
        try:
            at_us = int(clock.get_frame_time())
        except (AttributeError, TypeError, ValueError):
            return
        if self._last_frame_us.get(source) == at_us:
            return
        self._last_frame_us[source] = at_us
        frames = self.active["frames_us"]
        if len(frames) < 5000:
            frames.append({"source": source, "at_us": at_us})

    def _on_state_signal(self, *_args: Any) -> None:
        self._check_state()

    def _check_state(self) -> bool:
        if not self.active:
            return False
        target = self.active["target"]
        if self._target_reached(target):
            self._mark_state(target)
            if self._animation_complete(target):
                self._mark_complete(target)
        return False

    def _target_reached(self, target: str) -> bool:
        if target == "css":
            return self.active is not None and self.active["state_ns"] is not None
        if target == "agent-deck":
            lane = getattr(self.bar, "agent_session_lane", None)
            dropdown = getattr(lane, "dropdown", None)
            return bool(dropdown is not None and dropdown.get_visible())

        simple = {
            "launcher": self.notch.launcher,
            "tmux": self.notch.tmux,
            "cliphist": self.notch.cliphist,
            "tools": self.notch.tools,
            "overview": self.notch.overview,
            "emoji": self.notch.emoji,
            "power": self.notch.power,
        }
        if target in simple:
            return bool(
                self.notch._is_notch_open
                and self.notch.stack.get_visible_child() is simple[target]
            )
        if not self.notch._is_notch_open:
            return False
        if self.notch.stack.get_visible_child() is not self.notch.dashboard:
            return False

        sections = {
            "pins": self.notch.dashboard.pins,
            "kanban": self.notch.dashboard.kanban,
            "wallpapers": self.notch.dashboard.wallpapers,
            "mixer": self.notch.dashboard.mixer,
        }
        if target in sections:
            return self.notch.dashboard.stack.get_visible_child() is sections[target]
        if self.notch.dashboard.stack.get_visible_child() is not self.notch.dashboard.widgets:
            return False
        if target == "bluetooth":
            return self.notch.applet_stack.get_visible_child() is self.notch.btdevices
        if target == "dashboard":
            return self.notch.applet_stack.get_visible_child() is self.notch.nhistory
        return False

    @staticmethod
    def _transition_running(widget: Any) -> bool:
        try:
            return bool(widget.get_property("transition-running"))
        except (AttributeError, TypeError):
            return False

    def _animation_complete(self, target: str) -> bool:
        if target == "css":
            return True
        if target == "agent-deck":
            lane = getattr(self.bar, "agent_session_lane", None)
            revealer = getattr(lane, "popover_revealer", None)
            return bool(
                revealer is not None
                and revealer.get_reveal_child()
                and revealer.get_child_revealed()
            )
        return bool(
            self.notch.notch_revealer.get_reveal_child()
            and self.notch.notch_revealer.get_child_revealed()
            and not self._transition_running(self.notch.stack)
            and not self._transition_running(self.notch.dashboard.stack)
        )

    def _write(self) -> None:
        if not self.active:
            return
        path = self._path(self.active["run_id"])
        temp = path.with_suffix(".tmp")
        try:
            temp.write_text(json.dumps(self.active, separators=(",", ":")), encoding="utf-8")
            os.chmod(temp, 0o600)
            os.replace(temp, path)
        except OSError:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
