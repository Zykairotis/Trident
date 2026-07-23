from __future__ import annotations

import json
import os
import shlex
import subprocess
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from gi.repository import Gio, GLib, GObject

import config.data as data


ACTIVE_STATUS = "running"
ATTENTION_STATUSES = {"approval_required", "error", "rate_limited", "waiting"}
STATUS_ORDER = {
    "error": 0,
    "approval_required": 0,
    "rate_limited": 1,
    "waiting": 2,
    "running": 3,
    "idle": 4,
    "stopped": 5,
}

TOOL_ALIASES = {
    "claude-code": "claude",
    "codex-cli": "codex",
    "cursor-agent": "cursor",
    "gemini-cli": "gemini",
    "hermes-agent": "hermes",
    "hermes-agent-cli": "hermes",
    "open-code": "opencode",
    "pi-cli": "pi",
    "piv": "pi",
}

def normalize_agent_tool(value: str) -> str:
    """Return stable icon/tool key for known Agent Deck command names."""
    raw = "-".join(str(value or "agent").strip().casefold().replace("_", "-").split())
    if raw in TOOL_ALIASES:
        return TOOL_ALIASES[raw]
    try:
        token = shlex.split(str(value or "agent"))[0]
    except (ValueError, IndexError):
        token = str(value or "agent")
    key = Path(token).name.casefold().replace("_", "-")
    return TOOL_ALIASES.get(key, key or "agent")


@dataclass(frozen=True)
class AgentSession:
    id: str
    title: str
    status: str
    path: str = ""
    tool: str = ""
    group: str = ""
    profile: str = "default"
    created_at: str = ""
    tmux_session: str = ""
    parent_session_id: str = ""
    parent_project_path: str = ""
    no_transition_notify: bool = False

    @classmethod
    def from_json(cls, value: dict) -> "AgentSession":
        tool = str(value.get("tool") or "")
        if tool.casefold() in {"", "agent", "shell"}:
            tool = str(value.get("command") or tool or "agent")
        return cls(
            id=str(value.get("id", "")),
            title=str(value.get("title") or value.get("id") or "Agent"),
            status=str(value.get("status") or "stopped").casefold(),
            path=str(value.get("path") or ""),
            tool=normalize_agent_tool(tool),
            group=str(value.get("group") or ""),
            profile=str(value.get("profile") or "default"),
            created_at=str(value.get("created_at") or ""),
            tmux_session=str(value.get("tmux_session") or ""),
            parent_session_id=str(value.get("parent_session_id") or ""),
            parent_project_path=str(value.get("parent_project_path") or ""),
            no_transition_notify=bool(value.get("no_transition_notify", False)),
        )


@dataclass(frozen=True)
class AgentRun:
    run_id: str
    session_id: str
    started_at: str
    finished_at: str | None = None
    status: str = "running"
    terminal_event: str | None = None


@dataclass(frozen=True)
class AgentEvent:
    session: AgentSession
    previous_status: str
    event_type: str
    run_id: str
    timestamp: str


class AgentDeckService(GObject.GObject):
    __gsignals__ = {
        "snapshot-changed": (GObject.SignalFlags.RUN_LAST, None, (object,)),
        "session-added": (GObject.SignalFlags.RUN_LAST, None, (object,)),
        "session-removed": (GObject.SignalFlags.RUN_LAST, None, (object,)),
        "status-changed": (GObject.SignalFlags.RUN_LAST, None, (object,)),
        "run-started": (GObject.SignalFlags.RUN_LAST, None, (object,)),
        "attention-required": (GObject.SignalFlags.RUN_LAST, None, (object,)),
        "service-error": (GObject.SignalFlags.RUN_LAST, None, (str,)),
        "action-finished": (GObject.SignalFlags.RUN_LAST, None, (str, bool, str)),
    }

    def __init__(self, poll_interval: int | None = None):
        super().__init__()
        self.poll_interval = max(
            1, int(poll_interval or getattr(data, "AGENT_DECK_POLL_INTERVAL", 3))
        )
        self.sessions: dict[str, AgentSession] = {}
        self.runs: dict[str, AgentRun] = {}
        self.last_error = ""
        self._timer_id = 0
        self._refresh_debounce_id = 0
        self._monitors = []
        self._polling = False
        self._stopped = False
        self._initialized = False
        self._state_path = (
            Path(GLib.get_user_state_dir()) / data.APP_NAME / "agent-deck" / "state.json"
        )
        self._persisted = self._load_state()

    def start(self) -> None:
        if self._timer_id or self._stopped:
            return
        self.refresh()
        monitored = self._start_monitors()
        fallback_interval = max(10, self.poll_interval) if monitored else self.poll_interval
        self._timer_id = GLib.timeout_add_seconds(fallback_interval, self._poll_tick)

    def stop(self) -> None:
        self._stopped = True
        if self._timer_id:
            GLib.source_remove(self._timer_id)
            self._timer_id = 0
        if self._refresh_debounce_id:
            GLib.source_remove(self._refresh_debounce_id)
            self._refresh_debounce_id = 0
        for monitor in self._monitors:
            monitor.cancel()
        self._monitors.clear()

    def _start_monitors(self) -> bool:
        data_dir = Path(GLib.get_user_data_dir()) / "agent-deck"
        paths = [data_dir / "hooks", data_dir / "profiles" / "default"]
        for path in paths:
            if not path.is_dir():
                continue
            try:
                monitor = Gio.File.new_for_path(str(path)).monitor_directory(
                    Gio.FileMonitorFlags.WATCH_MOVES, None
                )
                monitor.connect("changed", self._on_state_changed)
                self._monitors.append(monitor)
            except GLib.Error:
                continue
        return bool(self._monitors)

    def _on_state_changed(self, _monitor, file, _other_file, event_type) -> None:
        if self._stopped or event_type not in {
            Gio.FileMonitorEvent.CHANGED,
            Gio.FileMonitorEvent.CHANGES_DONE_HINT,
            Gio.FileMonitorEvent.CREATED,
            Gio.FileMonitorEvent.DELETED,
            Gio.FileMonitorEvent.MOVED_IN,
            Gio.FileMonitorEvent.MOVED_OUT,
        }:
            return
        name = file.get_basename() or ""
        if not (name.endswith(".json") or name.startswith("state.db")):
            return
        if self._refresh_debounce_id:
            GLib.source_remove(self._refresh_debounce_id)
        self._refresh_debounce_id = GLib.timeout_add(75, self._refresh_from_event)

    def _refresh_from_event(self) -> bool:
        self._refresh_debounce_id = 0
        self.refresh()
        return False

    def _poll_tick(self) -> bool:
        self.refresh()
        return not self._stopped

    def refresh(self) -> None:
        if self._polling or self._stopped:
            return
        self._polling = True
        threading.Thread(target=self._poll_worker, daemon=True).start()

    def _poll_worker(self) -> None:
        try:
            result = subprocess.run(
                ["agent-deck", "list", "--json"],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            )
            payload = json.loads(result.stdout)
            if not isinstance(payload, list):
                raise ValueError("agent-deck list returned non-list JSON")
            snapshot = {
                session.id: session
                for session in (AgentSession.from_json(item) for item in payload)
                if session.id
            }
            GLib.idle_add(self._apply_snapshot, snapshot)
        except (OSError, ValueError, json.JSONDecodeError, subprocess.SubprocessError) as error:
            GLib.idle_add(self._set_error, str(error))

    def _set_error(self, message: str) -> bool:
        self._polling = False
        if message != self.last_error:
            self.last_error = message
            self.emit("service-error", message)
        return False

    def _apply_snapshot(self, snapshot: dict[str, AgentSession]) -> bool:
        previous = self.sessions
        self.sessions = snapshot
        self._polling = False
        self.last_error = ""

        if not self._initialized:
            self._restore_or_seed_runs(snapshot)
            self._initialized = True
            self._save_state()
            self.emit("snapshot-changed", self.sorted_sessions())
            return False

        for session_id, session in snapshot.items():
            old = previous.get(session_id)
            if old is None:
                self.emit("session-added", session)
                if session.status == ACTIVE_STATUS:
                    self._start_run(session)
                continue
            if old.status != session.status:
                self._handle_transition(old, session)

        for session_id, session in previous.items():
            if session_id not in snapshot:
                self.emit("session-removed", session)

        if snapshot != previous:
            self._save_state()
            self.emit("snapshot-changed", self.sorted_sessions())
        return False

    def _handle_transition(self, old: AgentSession, current: AgentSession) -> None:
        previous_status = old.status
        current_status = current.status
        if current_status == ACTIVE_STATUS and previous_status != ACTIVE_STATUS:
            run = self._start_run(current)
            event_type = "run_resumed" if previous_status in {"waiting", "error"} else "run_started"
            event = self._event(current, previous_status, event_type, run.run_id)
            self.emit("run-started", event)
        else:
            run = self.runs.get(current.id)
            event_type = {
                ("running", "waiting"): "waiting_for_input",
                ("running", "idle"): "run_finished_or_idle",
                ("running", "error"): "run_error",
                ("running", "stopped"): "run_stopped",
            }.get((previous_status, current_status), f"status_{current_status}")
            run_id = run.run_id if run else ""
            event = self._event(current, previous_status, event_type, run_id)
            if run and previous_status == ACTIVE_STATUS and current_status != ACTIVE_STATUS:
                self.runs[current.id] = AgentRun(
                    run_id=run.run_id,
                    session_id=run.session_id,
                    started_at=run.started_at,
                    finished_at=event.timestamp,
                    status=current_status,
                    terminal_event=event_type,
                )
        self.emit("status-changed", event)
        if event.event_type in {
            "waiting_for_input",
            "run_error",
            "run_stopped",
        } and not current.no_transition_notify:
            key = f"{current.profile}:{current.id}:{event.run_id}:{event.event_type}"
            if key != self._persisted.get("last_notification_key"):
                self._persisted["last_notification_key"] = key
                self.emit("attention-required", event)

    def _start_run(self, session: AgentSession) -> AgentRun:
        run = AgentRun(
            run_id=str(uuid.uuid4()),
            session_id=session.id,
            started_at=datetime.now().astimezone().isoformat(),
        )
        self.runs[session.id] = run
        return run

    def _event(
        self, session: AgentSession, previous_status: str, event_type: str, run_id: str
    ) -> AgentEvent:
        return AgentEvent(
            session=session,
            previous_status=previous_status,
            event_type=event_type,
            run_id=run_id,
            timestamp=datetime.now().astimezone().isoformat(),
        )

    def sorted_sessions(self) -> list[AgentSession]:
        return sorted(
            self.sessions.values(),
            key=lambda session: (
                STATUS_ORDER.get(session.status, 99),
                session.title.casefold(),
            ),
        )

    def counts(self) -> dict[str, int]:
        counts = {status: 0 for status in STATUS_ORDER}
        for session in self.sessions.values():
            counts[session.status] = counts.get(session.status, 0) + 1
        counts["total"] = len(self.sessions)
        counts["attention"] = sum(
            count for status, count in counts.items() if status in ATTENTION_STATUSES
        )
        return counts

    def run_started_at(self, session_id: str) -> datetime | None:
        run = self.runs.get(session_id)
        if not run:
            return None
        try:
            return datetime.fromisoformat(run.started_at)
        except ValueError:
            return None

    def output(self, session_id: str, callback: Callable[[bool, str], None]) -> None:
        self._run_action(
            "output",
            ["agent-deck", "session", "output", session_id, "--json"],
            callback,
            parse_output=True,
        )

    def send_task(self, session_id: str, message: str, callback=None) -> None:
        message = message.strip()
        if not message:
            if callback:
                callback(False, "Task cannot be empty")
            return
        self._run_action(
            "send-task",
            ["agent-deck", "session", "send", session_id, message, "--no-wait"],
            callback,
        )

    def start_session(self, session_id: str, callback=None) -> None:
        self._run_action(
            "start", ["agent-deck", "session", "start", session_id], callback
        )

    def restart_session(self, session_id: str, callback=None) -> None:
        self._run_action(
            "restart", ["agent-deck", "session", "restart", session_id], callback
        )

    def stop_session(self, session_id: str, callback=None) -> None:
        self._run_action(
            "stop", ["agent-deck", "session", "stop", session_id], callback
        )

    def attach(self, session_id: str) -> None:
        self._launch_terminal(["agent-deck", "session", "attach", session_id])

    def open_tui(self, session_id: str = "") -> None:
        command = ["agent-deck"]
        if session_id:
            command.extend(["--select", session_id])
        self._launch_terminal(command)

    def _launch_terminal(self, command: list[str]) -> None:
        terminal = shlex.split(getattr(data, "TERMINAL_COMMAND", "kitty -e"))
        try:
            subprocess.Popen(
                terminal + command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as error:
            self.emit("service-error", str(error))

    def _run_action(
        self,
        name: str,
        command: list[str],
        callback: Callable[[bool, str], None] | None,
        parse_output: bool = False,
    ) -> None:
        def worker():
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                message = result.stdout.strip() or result.stderr.strip()
                if parse_output and result.returncode == 0:
                    try:
                        parsed = json.loads(result.stdout)
                        message = str(parsed.get("content", message))
                    except (ValueError, AttributeError):
                        pass
                success = result.returncode == 0
            except (OSError, subprocess.SubprocessError) as error:
                success, message = False, str(error)
            GLib.idle_add(self._finish_action, name, success, message, callback)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_action(self, name, success, message, callback) -> bool:
        self.emit("action-finished", name, success, message)
        if callback:
            callback(success, message)
        if success and name != "output":
            GLib.timeout_add(350, self._refresh_once)
        return False

    def _refresh_once(self) -> bool:
        self.refresh()
        return False

    def _load_state(self) -> dict:
        try:
            return json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _restore_or_seed_runs(self, snapshot: dict[str, AgentSession]) -> None:
        saved_runs = self._persisted.get("runs", {})
        for session_id, session in snapshot.items():
            saved = saved_runs.get(session_id)
            if saved and saved.get("status") == session.status:
                try:
                    self.runs[session_id] = AgentRun(**saved)
                    continue
                except TypeError:
                    pass
            if session.status == ACTIVE_STATUS:
                self._start_run(session)

    def _save_state(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        self._persisted["statuses"] = {
            session_id: session.status for session_id, session in self.sessions.items()
        }
        self._persisted["runs"] = {
            session_id: asdict(run) for session_id, run in self.runs.items()
        }
        temporary = self._state_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(self._persisted, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temporary, self._state_path)
