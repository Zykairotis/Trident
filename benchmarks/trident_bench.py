#!/usr/bin/env python3
"""Benchmark live Trident shortcuts at idle and under controlled CPU pressure."""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import signal
import statistics
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable


PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESULTS_ROOT = PROJECT_ROOT / "benchmark-results"
PROBE_ROOT = Path(
    os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache"))
) / "trident" / "benchmark-probe"

TRIDENT_MARKERS = (
    "fabric-cli exec trident",
    "/.config/trident/",
    "killall trident",
)
SAFE_CATEGORIES = {"ui", "safe-static"}

MODIFIERS = {
    1: 42,   # KEY_LEFTSHIFT
    4: 29,   # KEY_LEFTCTRL
    8: 56,   # KEY_LEFTALT
    64: 125, # KEY_LEFTMETA
}
MODIFIER_MASK = 1 | 4 | 8 | 64
KEY_CODES = {
    "ESCAPE": 1,
    "TAB": 15,
    "RETURN": 28,
    "ENTER": 28,
    "KP_ENTER": 96,
    "SPACE": 57,
    "COMMA": 51,
    "PERIOD": 52,
    "LEFT": 105,
    "RIGHT": 106,
    "UP": 103,
    "DOWN": 108,
    "0": 11,
    "1": 2,
    "2": 3,
    "3": 4,
    "4": 5,
    "5": 6,
    "6": 7,
    "7": 8,
    "8": 9,
    "9": 10,
    "A": 30,
    "B": 48,
    "C": 46,
    "D": 32,
    "E": 18,
    "F": 33,
    "G": 34,
    "H": 35,
    "I": 23,
    "J": 36,
    "K": 37,
    "L": 38,
    "M": 50,
    "N": 49,
    "O": 24,
    "P": 25,
    "Q": 16,
    "R": 19,
    "S": 31,
    "T": 20,
    "U": 22,
    "V": 47,
    "W": 17,
    "X": 45,
    "Y": 21,
    "Z": 44,
}

TARGET_NAMES = {
    "dashboard": "Dashboard",
    "bluetooth": "Bluetooth",
    "pins": "Pins",
    "kanban": "Kanban",
    "launcher": "App Launcher",
    "tmux": "Tmux",
    "cliphist": "Clipboard History",
    "tools": "Toolbox",
    "overview": "Overview",
    "wallpapers": "Wallpapers",
    "emoji": "Emoji Picker",
    "power": "Power Menu",
    "mixer": "Audio Mixer",
    "agent-deck": "Agent Deck",
    "css": "Reload CSS",
}


class HarnessError(RuntimeError):
    pass


@dataclass(frozen=True)
class Shortcut:
    name: str
    modmask: int
    key: str
    command: str
    category: str
    target: str | None
    skip_reason: str = ""

    @property
    def label(self) -> str:
        parts: list[str] = []
        if self.modmask & 64:
            parts.append("SUPER")
        if self.modmask & 4:
            parts.append("CTRL")
        if self.modmask & 8:
            parts.append("ALT")
        if self.modmask & 1:
            parts.append("SHIFT")
        parts.append(self.key)
        return "+".join(parts)


@dataclass
class Trial:
    run_id: str
    phase: str
    shortcut_name: str
    shortcut: str
    target: str
    repetition: int
    success: bool
    error: str = ""
    handler_latency_ms: float | None = None
    state_latency_ms: float | None = None
    animation_latency_ms: float | None = None
    frame_budget_ms: float = 0.0
    frame_count: int = 0
    frame_mean_ms: float | None = None
    frame_p95_ms: float | None = None
    frame_max_ms: float | None = None
    jank_frames: int = 0
    severe_jank_frames: int = 0
    trident_cpu_peak_percent: float | None = None
    trident_cpu_p95_percent: float | None = None
    trident_rss_peak_mib: float | None = None
    probe: dict[str, Any] = field(default_factory=dict)


def percentile(values: Iterable[float], pct: float) -> float | None:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return None
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * pct / 100.0
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    fraction = rank - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def run(
    command: list[str],
    env: dict[str, str],
    timeout: float = 15,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        env=env,
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    if check and result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "command failed"
        raise HarnessError(f"{' '.join(command)}: {detail}")
    return result


def desktop_env() -> dict[str, str]:
    env = os.environ.copy()
    runtime = env.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env["XDG_RUNTIME_DIR"] = runtime
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus")
    env.setdefault("YDOTOOL_SOCKET", f"{runtime}/.ydotool_socket")
    return env


def discover_instance(env: dict[str, str]) -> tuple[str, dict[str, Any]]:
    instances = json.loads(run(["hyprctl", "-j", "instances"], env).stdout)
    if not instances:
        raise HarnessError("No running Hyprland instance found")
    instance = instances[0]
    signature = str(instance["instance"])
    env["HYPRLAND_INSTANCE_SIGNATURE"] = signature
    if instance.get("wl_socket"):
        env.setdefault("WAYLAND_DISPLAY", str(instance["wl_socket"]))
    return signature, instance


def hypr_json(env: dict[str, str], instance: str, command: str) -> Any:
    return json.loads(
        run(["hyprctl", "-i", instance, "-j", command], env, timeout=20).stdout
    )


def bind_identity(bind: dict[str, Any]) -> tuple[int, str, str, bool]:
    return (
        int(bind.get("modmask", 0)),
        str(bind.get("key", "")).upper(),
        str(bind.get("submap", "")),
        bool(bind.get("release", False)),
    )


def classify_trident_bind(bind: dict[str, Any]) -> Shortcut | None:
    command = str(bind.get("arg", ""))
    if not any(marker in command for marker in TRIDENT_MARKERS):
        return None
    if bind.get("submap"):
        return None

    modmask = int(bind.get("modmask", 0))
    key = str(bind.get("key", "")).upper()
    page = re.search(r'notch\.open_notch\([\\\"]+([^\\\"]+)', command)
    if page:
        target = page.group(1)
        return Shortcut(
            TARGET_NAMES.get(target, target.title()), modmask, key, command, "ui", target
        )
    if "agent_session_lane.toggle_popover" in command:
        return Shortcut("Agent Deck", modmask, key, command, "ui", "agent-deck")
    if "app.set_css" in command:
        return Shortcut("Reload CSS", modmask, key, command, "safe-static", "css")
    if "set_random_wallpaper" in command:
        return Shortcut(
            "Random Wallpaper",
            modmask,
            key,
            command,
            "stateful",
            None,
            "Changes wallpaper and generated theme",
        )
    if "toggle_inhibit" in command:
        return Shortcut(
            "Toggle Caffeine",
            modmask,
            key,
            command,
            "stateful",
            None,
            "Changes idle-inhibitor state",
        )
    if "killall trident" in command:
        return Shortcut(
            "Restart Trident",
            modmask,
            key,
            command,
            "disruptive",
            None,
            "Replaces the process under measurement",
        )
    if "ui_debug" in command:
        return Shortcut(
            "UI Debug Picker",
            modmask,
            key,
            command,
            "interactive",
            None,
            "Requires pointer interaction and enters a submap",
        )
    if "/config/config.py" in command:
        return Shortcut(
            "Settings Window",
            modmask,
            key,
            command,
            "interactive",
            None,
            "Launches a separate persistent GUI",
        )
    if "notify-send" in command:
        return Shortcut(
            "Test Notification",
            modmask,
            key,
            command,
            "noisy",
            None,
            "Creates an actionable notification",
        )
    return Shortcut(
        "Unclassified Trident Bind",
        modmask,
        key,
        command,
        "unknown",
        None,
        "No safe state assertion is defined",
    )


def classify_live_binds(binds: list[dict[str, Any]]) -> list[Shortcut]:
    groups: dict[tuple[int, str, str, bool], list[dict[str, Any]]] = {}
    for bind in binds:
        groups.setdefault(bind_identity(bind), []).append(bind)

    shortcuts: list[Shortcut] = []
    seen: set[tuple[int, str, str]] = set()
    for bind in binds:
        shortcut = classify_trident_bind(bind)
        if shortcut is None:
            continue
        peers = groups.get(bind_identity(bind), [])
        conflicts = [
            peer
            for peer in peers
            if peer is not bind
            and (
                str(peer.get("dispatcher", "")) != str(bind.get("dispatcher", ""))
                or str(peer.get("arg", "")) != str(bind.get("arg", ""))
            )
        ]
        if conflicts:
            actions: list[str] = []
            for peer in conflicts:
                action = " ".join(
                    value
                    for value in (
                        str(peer.get("dispatcher", "")).strip(),
                        str(peer.get("arg", "")).strip(),
                    )
                    if value
                )
                if action and action not in actions:
                    actions.append(action)
            shortcut = replace(
                shortcut,
                category="conflict",
                target=None,
                skip_reason="Same live key also executes: " + "; ".join(actions),
            )
        unique = (shortcut.modmask, shortcut.key, shortcut.command)
        if unique not in seen:
            seen.add(unique)
            shortcuts.append(shortcut)
    return shortcuts


def discover_shortcuts(env: dict[str, str], instance: str) -> list[Shortcut]:
    return classify_live_binds(hypr_json(env, instance, "binds"))


def key_events(shortcut: Shortcut) -> list[str]:
    if shortcut.modmask & ~MODIFIER_MASK:
        raise HarnessError(f"Unsupported modifier mask for {shortcut.label}")
    keycode = KEY_CODES.get(shortcut.key)
    if keycode is None:
        raise HarnessError(f"No evdev keycode mapping for {shortcut.key}")
    modifiers = [code for bit, code in MODIFIERS.items() if shortcut.modmask & bit]
    events = [f"{code}:1" for code in modifiers]
    events.extend((f"{keycode}:1", f"{keycode}:0"))
    events.extend(f"{code}:0" for code in reversed(modifiers))
    return events


def inject(shortcut: Shortcut, env: dict[str, str]) -> int:
    socket_path = Path(env["YDOTOOL_SOCKET"])
    if not socket_path.exists():
        raise HarnessError(f"ydotool socket missing: {socket_path}")
    at_ns = time.perf_counter_ns()
    run(["ydotool", "key", *key_events(shortcut)], env, timeout=5)
    return at_ns


def fabric(expression: str, env: dict[str, str], timeout: float = 5) -> None:
    run(["fabric-cli", "exec", "trident", expression], env, timeout=timeout)


def reset_ui(env: dict[str, str]) -> None:
    try:
        fabric(
            "notch.close_notch(); bar.agent_session_lane._close_dropdown()",
            env,
            timeout=3,
        )
    except HarnessError:
        pass
    time.sleep(0.10)


def trident_pid() -> int:
    result = subprocess.run(["pgrep", "-xo", "trident"], text=True, capture_output=True)
    if result.returncode != 0 or not result.stdout.strip():
        raise HarnessError("Trident is not running")
    return int(result.stdout.strip())


@dataclass
class Sample:
    cpu: float
    rss_mib: float


class ProcessSampler:
    def __init__(self, pid: int, interval: float = 0.02):
        self.pid = pid
        self.interval = interval
        self.samples: list[Sample] = []
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.ticks = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
        self.page_size = os.sysconf("SC_PAGE_SIZE")

    def _read(self) -> tuple[int, int]:
        text = Path(f"/proc/{self.pid}/stat").read_text(encoding="utf-8")
        fields = text[text.rfind(")") + 2 :].split()
        return int(fields[11]) + int(fields[12]), int(fields[21])

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)

    def _loop(self) -> None:
        try:
            old_ticks, _ = self._read()
        except (OSError, ValueError, IndexError):
            return
        old_ns = time.perf_counter_ns()
        while not self.stop_event.wait(self.interval):
            try:
                ticks, rss_pages = self._read()
            except (OSError, ValueError, IndexError):
                return
            now = time.perf_counter_ns()
            elapsed = (now - old_ns) / 1_000_000_000
            cpu = 100.0 * ((ticks - old_ticks) / self.ticks) / elapsed if elapsed else 0.0
            rss = rss_pages * self.page_size / (1024 * 1024)
            self.samples.append(Sample(cpu, rss))
            old_ticks, old_ns = ticks, now

    def summary(self) -> dict[str, float | None]:
        if not self.samples:
            return {"cpu_peak": None, "cpu_p95": None, "rss_peak": None}
        cpus = [sample.cpu for sample in self.samples]
        rss = [sample.rss_mib for sample in self.samples]
        return {
            "cpu_peak": max(cpus),
            "cpu_p95": percentile(cpus, 95),
            "rss_peak": max(rss),
        }


class CpuPressure:
    def __init__(
        self,
        workers: int,
        load: int,
        method: str,
        log_path: Path,
    ):
        self.workers = workers
        self.load = load
        self.method = method
        self.log_path = log_path
        self.process: subprocess.Popen[str] | None = None
        self.handle: Any = None

    def start(self) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.log_path.open("w", encoding="utf-8")
        self.process = subprocess.Popen(
            [
                "stress-ng",
                "--cpu",
                str(self.workers),
                "--cpu-load",
                str(self.load),
                "--cpu-method",
                self.method,
                "--metrics-brief",
            ],
            stdout=self.handle,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.process.wait(timeout=2)
        if self.handle:
            self.handle.close()


def probe_path(run_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", run_id).strip("._") or "run"
    return PROBE_ROOT / f"{safe}.json"


def read_probe(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def wait_probe(path: Path, timeout: float) -> dict[str, Any] | None:
    deadline = time.monotonic() + timeout
    latest = None
    while time.monotonic() < deadline:
        latest = read_probe(path)
        if latest and latest.get("animation_done_ns") is not None:
            return latest
        time.sleep(0.005)
    return latest


def frame_intervals(probe: dict[str, Any]) -> list[float]:
    sources: dict[str, list[int]] = {}
    for frame in probe.get("frames_us", []):
        try:
            sources.setdefault(str(frame["source"]), []).append(int(frame["at_us"]))
        except (KeyError, TypeError, ValueError):
            continue
    intervals: list[float] = []
    for values in sources.values():
        ordered = sorted(set(values))
        intervals.extend(
            (right - left) / 1000.0
            for left, right in zip(ordered, ordered[1:])
            if right > left
        )
    return intervals


def build_trial(
    run_id: str,
    phase: str,
    shortcut: Shortcut,
    repetition: int,
    injected_ns: int,
    refresh: float,
    probe: dict[str, Any] | None,
    proc: dict[str, float | None],
    error: str,
) -> Trial:
    budget = 1000.0 / refresh if refresh > 0 else 16.6667
    if not probe:
        return Trial(
            run_id,
            phase,
            shortcut.name,
            shortcut.label,
            shortcut.target or "",
            repetition,
            False,
            error or "No probe output",
            frame_budget_ms=budget,
            trident_cpu_peak_percent=proc["cpu_peak"],
            trident_cpu_p95_percent=proc["cpu_p95"],
            trident_rss_peak_mib=proc["rss_peak"],
        )

    def latency(field: str) -> float | None:
        value = probe.get(field)
        if isinstance(value, int) and value >= injected_ns:
            return (value - injected_ns) / 1_000_000
        return None

    intervals = frame_intervals(probe)
    success = probe.get("handler_ns") is not None and probe.get("animation_done_ns") is not None and not error
    return Trial(
        run_id=run_id,
        phase=phase,
        shortcut_name=shortcut.name,
        shortcut=shortcut.label,
        target=shortcut.target or "",
        repetition=repetition,
        success=success,
        error=error or ("Target or animation completion was not observed" if not success else ""),
        handler_latency_ms=latency("handler_ns"),
        state_latency_ms=latency("state_ns"),
        animation_latency_ms=latency("animation_done_ns"),
        frame_budget_ms=budget,
        frame_count=len(intervals) + (1 if intervals else 0),
        frame_mean_ms=statistics.fmean(intervals) if intervals else None,
        frame_p95_ms=percentile(intervals, 95),
        frame_max_ms=max(intervals) if intervals else None,
        jank_frames=sum(value > budget * 1.5 for value in intervals),
        severe_jank_frames=sum(value > budget * 2.5 for value in intervals),
        trident_cpu_peak_percent=proc["cpu_peak"],
        trident_cpu_p95_percent=proc["cpu_p95"],
        trident_rss_peak_mib=proc["rss_peak"],
        probe=probe,
    )


def run_trial(
    shortcut: Shortcut,
    phase: str,
    repetition: int,
    refresh: float,
    env: dict[str, str],
    timeout: float,
) -> Trial:
    if not shortcut.target:
        raise HarnessError(f"No measurable target for {shortcut.name}")
    reset_ui(env)
    pid = trident_pid()
    run_id = f"{phase}-{shortcut.target}-{repetition}-{uuid.uuid4().hex[:8]}"
    path = probe_path(run_id)
    path.unlink(missing_ok=True)
    fabric(f"benchmark_probe.arm({run_id!r}, {shortcut.target!r})", env)

    sampler = ProcessSampler(pid)
    sampler.start()
    injected_ns = 0
    error = ""
    probe = None
    try:
        injected_ns = inject(shortcut, env)
        probe = wait_probe(path, timeout)
    except Exception as exc:
        error = str(exc)
    finally:
        try:
            fabric(f"benchmark_probe.finish({run_id!r})", env)
        except HarnessError as exc:
            if not error:
                error = str(exc)
        sampler.stop()
        probe = read_probe(path) or probe
        reset_ui(env)

    return build_trial(
        run_id,
        phase,
        shortcut,
        repetition,
        injected_ns,
        refresh,
        probe,
        sampler.summary(),
        error,
    )


def monitor_refresh(env: dict[str, str], instance: str) -> float:
    monitors = hypr_json(env, instance, "monitors")
    monitor = next((item for item in monitors if item.get("focused")), None)
    monitor = monitor or (monitors[0] if monitors else {})
    try:
        return float(monitor.get("refreshRate", 60.0))
    except (TypeError, ValueError):
        return 60.0


def select_shortcuts(shortcuts: list[Shortcut], only: list[str]) -> list[Shortcut]:
    selected = [item for item in shortcuts if item.category in SAFE_CATEGORIES and item.target]
    if not only:
        return selected
    needles = [item.casefold() for item in only]
    return [
        item
        for item in selected
        if any(
            needle in item.name.casefold()
            or needle in item.label.casefold()
            or (item.target and needle in item.target.casefold())
            for needle in needles
        )
    ]


def aggregate(trials: list[Trial]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[Trial]] = {}
    for trial in trials:
        groups.setdefault((trial.phase, trial.shortcut_name), []).append(trial)
    rows: list[dict[str, Any]] = []
    for (phase, name), group in sorted(groups.items()):
        handler = [x.handler_latency_ms for x in group if x.handler_latency_ms is not None]
        animation = [x.animation_latency_ms for x in group if x.animation_latency_ms is not None]
        frames = [x.frame_p95_ms for x in group if x.frame_p95_ms is not None]
        rows.append(
            {
                "phase": phase,
                "shortcut_name": name,
                "shortcut": group[0].shortcut,
                "runs": len(group),
                "successes": sum(x.success for x in group),
                "handler_median_ms": statistics.median(handler) if handler else None,
                "handler_p95_ms": percentile(handler, 95),
                "animation_median_ms": statistics.median(animation) if animation else None,
                "animation_p95_ms": percentile(animation, 95),
                "frame_p95_ms": percentile(frames, 95),
                "jank_frames": sum(x.jank_frames for x in group),
                "severe_jank_frames": sum(x.severe_jank_frames for x in group),
                "cpu_peak_percent": max(
                    (x.trident_cpu_peak_percent for x in group if x.trident_cpu_peak_percent is not None),
                    default=None,
                ),
                "rss_peak_mib": max(
                    (x.trident_rss_peak_mib for x in group if x.trident_rss_peak_mib is not None),
                    default=None,
                ),
            }
        )
    return rows


def comparisons(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["shortcut_name"], {})[row["phase"]] = row
    result: list[dict[str, Any]] = []
    for name, phases in sorted(grouped.items()):
        base = phases.get("baseline")
        stress = phases.get("stress")
        if not base or not stress:
            continue
        base_latency = base.get("animation_p95_ms")
        stress_latency = stress.get("animation_p95_ms")
        ratio = (
            stress_latency / base_latency
            if isinstance(base_latency, (int, float))
            and base_latency > 0
            and isinstance(stress_latency, (int, float))
            else None
        )
        regression = bool(
            isinstance(stress_latency, (int, float))
            and (
                stress_latency > 750
                or (ratio is not None and ratio > 1.5 and stress_latency - base_latency > 25)
            )
        )
        result.append(
            {
                "shortcut_name": name,
                "shortcut": base["shortcut"],
                "baseline_handler_p95_ms": base.get("handler_p95_ms"),
                "stress_handler_p95_ms": stress.get("handler_p95_ms"),
                "baseline_animation_p95_ms": base_latency,
                "stress_animation_p95_ms": stress_latency,
                "ratio": ratio,
                "stress_frame_p95_ms": stress.get("frame_p95_ms"),
                "stress_jank_frames": stress.get("jank_frames"),
                "regression": regression,
            }
        )
    return result


def append_checkpoint(output: Path, trial: Trial) -> None:
    output.mkdir(parents=True, exist_ok=True)
    row = asdict(trial)
    row.pop("probe", None)
    with (output / "checkpoint.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, separators=(",", ":")) + "\n")


def number(value: Any, digits: int = 1) -> str:
    return "-" if value is None else f"{float(value):.{digits}f}"


def write_reports(
    output: Path,
    metadata: dict[str, Any],
    shortcuts: list[Shortcut],
    trials: list[Trial],
) -> None:
    output.mkdir(parents=True, exist_ok=True)
    aggregate_rows = aggregate(trials)
    compare_rows = comparisons(aggregate_rows)
    payload = {
        "metadata": metadata,
        "shortcuts": [asdict(item) | {"shortcut": item.label} for item in shortcuts],
        "trials": [asdict(item) for item in trials],
        "aggregate": aggregate_rows,
        "comparisons": compare_rows,
    }
    (output / "results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    compact_trials = []
    for trial in trials:
        row = asdict(trial)
        row.pop("probe", None)
        compact_trials.append(row)
    if compact_trials:
        with (output / "trials.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(compact_trials[0]))
            writer.writeheader()
            writer.writerows(compact_trials)
    if aggregate_rows:
        with (output / "aggregate.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(aggregate_rows[0]))
            writer.writeheader()
            writer.writerows(aggregate_rows)

    lines = [
        "# Trident shortcut benchmark",
        "",
        f"Generated: {metadata['generated_at']}",
        f"Display refresh: {metadata['refresh_rate_hz']:.3f} Hz",
        f"Frame budget: {metadata['frame_budget_ms']:.3f} ms",
        f"Stress: {metadata['stress_workers']} workers, {metadata['stress_cpu_load']}%, {metadata['stress_cpu_method']}",
        "",
        "## Baseline versus CPU pressure",
        "",
        "| Shortcut | Handler p95 idle | Handler p95 stress | Animation p95 idle | Animation p95 stress | Ratio | Stress frame p95 | Jank | Status |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in compare_rows:
        ratio = "-" if row["ratio"] is None else f"{row['ratio']:.2f}x"
        lines.append(
            "| {name} (`{shortcut}`) | {bh} ms | {sh} ms | {ba} ms | {sa} ms | {ratio} | {frame} ms | {jank} | {status} |".format(
                name=row["shortcut_name"],
                shortcut=row["shortcut"],
                bh=number(row["baseline_handler_p95_ms"]),
                sh=number(row["stress_handler_p95_ms"]),
                ba=number(row["baseline_animation_p95_ms"]),
                sa=number(row["stress_animation_p95_ms"]),
                ratio=ratio,
                frame=number(row["stress_frame_p95_ms"], 2),
                jank=row["stress_jank_frames"],
                status="REGRESSION" if row["regression"] else "OK",
            )
        )

    lines.extend(
        [
            "",
            "## Live shortcut inventory",
            "",
            "| Shortcut | Name | Category | Automated | Reason |",
            "|---|---|---|---|---|",
        ]
    )
    for item in shortcuts:
        automated = "yes" if item.category in SAFE_CATEGORIES and item.target else "no"
        lines.append(
            f"| `{item.label}` | {item.name} | {item.category} | {automated} | {item.skip_reason or '-'} |"
        )

    failures = [trial for trial in trials if not trial.success]
    lines.extend(
        [
            "",
            "## Thresholds",
            "",
            "- Jank: frame interval above 1.5 times the live monitor frame budget.",
            "- Severe jank: frame interval above 2.5 times the frame budget.",
            "- Regression: stressed animation p95 above 750 ms, or more than 50% and 25 ms above idle.",
            f"- Failed trials: {len(failures)} of {len(trials)}.",
            "- stress-ng is used as a load generator; bogo-ops are not application benchmark scores.",
        ]
    )
    if failures:
        lines.extend(["", "## Failures", ""])
        for trial in failures:
            lines.append(f"- {trial.phase} / {trial.shortcut_name}: {trial.error}")
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def print_inventory(shortcuts: list[Shortcut]) -> None:
    print(f"{'SHORTCUT':<24} {'CATEGORY':<13} {'TARGET':<16} NAME")
    print("-" * 90)
    for item in shortcuts:
        print(f"{item.label:<24} {item.category:<13} {(item.target or '-'):16} {item.name}")
        if item.skip_reason:
            print(f"  reason: {item.skip_reason}")


def probe_self_test(env: dict[str, str]) -> None:
    run_id = f"probe-check-{uuid.uuid4().hex[:8]}"
    path = probe_path(run_id)
    path.unlink(missing_ok=True)
    try:
        fabric(f"benchmark_probe.arm({run_id!r}, 'css')", env)
        fabric("app.set_css()", env)
        result = wait_probe(path, 2)
        fabric(f"benchmark_probe.finish({run_id!r})", env)
    except HarnessError as exc:
        raise HarnessError(
            "Running Trident does not expose benchmark_probe; restart Trident after installing the integration"
        ) from exc
    if not result or result.get("animation_done_ns") is None:
        raise HarnessError("Benchmark probe CSS self-test failed")


def parse_args(argv: list[str]) -> argparse.Namespace:
    cpu_count = os.cpu_count() or 2
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=2.5)
    parser.add_argument("--warmup", type=float, default=3.0)
    parser.add_argument("--cooldown", type=float, default=2.0)
    parser.add_argument("--workers", type=int, default=max(1, int(cpu_count * 0.85)))
    parser.add_argument("--cpu-load", type=int, default=95)
    parser.add_argument("--cpu-method", default="matrixprod")
    parser.add_argument("--phase", choices=("baseline", "stress", "both"), default="both")
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--output", type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    env = desktop_env()
    pressure: CpuPressure | None = None
    try:
        instance, instance_data = discover_instance(env)
        shortcuts = discover_shortcuts(env, instance)
        if not shortcuts:
            raise HarnessError("No live Trident shortcuts found")
        if args.list:
            print_inventory(shortcuts)
            return 0

        selected = select_shortcuts(shortcuts, args.only)
        if not selected and not args.dry_run:
            raise HarnessError("No safe measurable shortcuts matched")
        refresh = monitor_refresh(env, instance)
        repeats = 1 if args.quick else max(1, args.repeats)
        warmup = 1.5 if args.quick else max(0.0, args.warmup)
        cooldown = 1.0 if args.quick else max(0.0, args.cooldown)
        output = (args.output or RESULTS_ROOT / datetime.now().strftime("%Y%m%d-%H%M%S")).resolve()
        metadata = {
            "generated_at": datetime.now().isoformat(),
            "hostname": os.uname().nodename,
            "hyprland_instance": instance,
            "hyprland_pid": instance_data.get("pid"),
            "refresh_rate_hz": refresh,
            "frame_budget_ms": 1000.0 / refresh,
            "stress_workers": max(1, args.workers),
            "stress_cpu_load": max(1, min(100, args.cpu_load)),
            "stress_cpu_method": args.cpu_method,
            "repeats": repeats,
            "selected": [item.name for item in selected],
            "dry_run": args.dry_run,
        }
        if args.dry_run:
            write_reports(output, metadata, shortcuts, [])
            print(f"Dry-run report: {output}")
            return 0

        probe_self_test(env)
        trials: list[Trial] = []
        phases = ["baseline", "stress"] if args.phase == "both" else [args.phase]
        for phase in phases:
            if phase == "stress":
                pressure = CpuPressure(
                    max(1, args.workers),
                    max(1, min(100, args.cpu_load)),
                    args.cpu_method,
                    output / "stress-ng.log",
                )
                pressure.start()
                time.sleep(warmup)
            for shortcut in selected:
                for repetition in range(1, repeats + 1):
                    print(f"[{phase}] {shortcut.name} {repetition}/{repeats} ({shortcut.label})", flush=True)
                    trial = run_trial(
                        shortcut,
                        phase,
                        repetition,
                        refresh,
                        env,
                        max(0.25, args.timeout),
                    )
                    trials.append(trial)
                    append_checkpoint(output, trial)
                    print(
                        "  {status} handler={handler}ms animation={animation}ms frame-p95={frame}ms jank={jank}".format(
                            status="ok" if trial.success else "FAIL",
                            handler=number(trial.handler_latency_ms),
                            animation=number(trial.animation_latency_ms),
                            frame=number(trial.frame_p95_ms, 2),
                            jank=trial.jank_frames,
                        ),
                        flush=True,
                    )
            if phase == "stress" and pressure:
                pressure.stop()
                pressure = None
                time.sleep(cooldown)

        write_reports(output, metadata, shortcuts, trials)
        failed = sum(not trial.success for trial in trials)
        regressed = sum(item["regression"] for item in comparisons(aggregate(trials)))
        print(f"Reports: {output}")
        print(f"Trials: {len(trials)}, failures: {failed}, regressions: {regressed}")
        return 1 if failed else 0
    except (HarnessError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        if pressure:
            pressure.stop()
        try:
            reset_ui(env)
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
