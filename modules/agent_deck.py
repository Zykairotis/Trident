from __future__ import annotations

import os
from datetime import datetime

from gi.repository import GLib, Gtk, Pango

from services.agent_deck import AgentDeckService, AgentSession


STATUS_LABELS = {
    "approval_required": "Approval required",
    "error": "Error",
    "idle": "Idle",
    "rate_limited": "Rate limited",
    "running": "Running",
    "stopped": "Stopped",
    "waiting": "Awaiting input",
}


def display_path(path: str) -> str:
    home = os.path.expanduser("~")
    return f"~{path[len(home):]}" if path.startswith(home) else path


def elapsed_text(started_at: datetime | None) -> str:
    if started_at is None:
        return ""
    seconds = max(0, int((datetime.now().astimezone() - started_at).total_seconds()))
    if seconds < 60:
        return "<1m"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m" if minutes else f"{hours}h"


def confirm(parent: Gtk.Widget, title: str, body: str) -> bool:
    toplevel = parent.get_toplevel()
    dialog = Gtk.MessageDialog(
        transient_for=toplevel if isinstance(toplevel, Gtk.Window) else None,
        modal=True,
        message_type=Gtk.MessageType.WARNING,
        buttons=Gtk.ButtonsType.CANCEL,
        text=title,
    )
    dialog.format_secondary_text(body)
    dialog.add_button("Stop session", Gtk.ResponseType.OK)
    response = dialog.run()
    dialog.destroy()
    return response == Gtk.ResponseType.OK


class AgentSessionCard(Gtk.Box):
    def __init__(
        self,
        service: AgentDeckService,
        session: AgentSession,
        compact: bool = False,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self.set_name("agent-session-card")
        self.get_style_context().add_class(f"status-{session.status}")
        self.service = service
        self.session = session
        self.compact = compact

        title = Gtk.Label(label=session.title, xalign=0)
        title.set_name("agent-session-title")
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_max_width_chars(32)
        status = Gtk.Label(label=STATUS_LABELS.get(session.status, session.status.title()))
        status.set_name("agent-session-status")
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        dot = Gtk.Label(label="●")
        dot.set_name("agent-status-dot")
        header.pack_start(dot, False, False, 0)
        header.pack_start(title, True, True, 0)
        header.pack_end(status, False, False, 0)
        self.pack_start(header, False, False, 0)

        profile = session.profile or "default"
        metadata = " · ".join(
            part
            for part in (session.tool.title(), session.group, profile)
            if part
        )
        meta_label = Gtk.Label(label=metadata, xalign=0)
        meta_label.set_name("agent-session-meta")
        self.pack_start(meta_label, False, False, 0)

        path = Gtk.Label(label=display_path(session.path), xalign=0)
        path.set_name("agent-session-path")
        path.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        path.set_max_width_chars(50)
        self.pack_start(path, False, False, 0)

        self.lifecycle = Gtk.Label(xalign=0)
        self.lifecycle.set_name("agent-session-lifecycle")
        self.pack_start(self.lifecycle, False, False, 0)
        self._update_lifecycle()
        self._clock_id = GLib.timeout_add_seconds(30, self._update_lifecycle)
        self.connect("destroy", self._on_destroy)

        self.message = Gtk.Label(xalign=0)
        self.message.set_name("agent-action-message")
        self.message.set_line_wrap(True)
        self.message.set_no_show_all(True)
        self.pack_start(self.message, False, False, 0)

        self.output_view = Gtk.TextView()
        self.output_view.set_name("agent-output-view")
        self.output_view.set_editable(False)
        self.output_view.set_cursor_visible(False)
        self.output_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        output_scroll = Gtk.ScrolledWindow()
        output_scroll.set_name("agent-output-scroll")
        output_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        output_scroll.set_size_request(-1, 120 if compact else 150)
        output_scroll.add(self.output_view)
        self.output_revealer = Gtk.Revealer()
        self.output_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.output_revealer.add(output_scroll)
        self.pack_start(self.output_revealer, False, False, 0)

        self.task_entry = Gtk.Entry()
        self.task_entry.set_placeholder_text(f"Next task for {session.title}")
        self.task_entry.connect("activate", self._send_task)
        send = self._button("Send", self._send_task, primary=True)
        task_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        task_row.pack_start(self.task_entry, True, True, 0)
        task_row.pack_end(send, False, False, 0)
        self.task_revealer = Gtk.Revealer()
        self.task_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.task_revealer.add(task_row)
        self.pack_start(self.task_revealer, False, False, 0)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        if session.status in {"waiting", "idle"}:
            actions.pack_start(self._button("Next task", self._toggle_task, primary=True), False, False, 0)
        elif session.status == "stopped":
            actions.pack_start(self._button("Start", self._start, primary=True), False, False, 0)
        actions.pack_start(self._button("Attach", self._attach), False, False, 0)
        actions.pack_start(self._button("Output", self._load_output), False, False, 0)
        if session.status in {"error", "stopped"}:
            actions.pack_start(self._button("Restart", self._restart), False, False, 0)
        if session.status not in {"stopped"}:
            actions.pack_end(self._button("Stop", self._stop), False, False, 0)
        self.pack_start(actions, False, False, 0)

    def _button(self, label, callback, primary=False):
        button = Gtk.Button(label=label)
        button.set_name("agent-action-button")
        if primary:
            button.get_style_context().add_class("primary")
        button.connect("clicked", callback)
        return button

    def _update_lifecycle(self, *_):
        duration = elapsed_text(self.service.run_started_at(self.session.id))
        status = self.session.status
        if status == "running":
            text = f"Run time {duration}" if duration else "Running"
        elif status == "waiting":
            text = f"Waiting for input · run time {duration}" if duration else "Waiting for input"
        elif status == "error":
            text = f"Run failed after {duration}" if duration else "Run failed"
        elif status == "stopped":
            text = f"Stopped after {duration}" if duration else "Stopped"
        else:
            text = STATUS_LABELS.get(status, status.title())
        self.lifecycle.set_text(text)
        return True

    def _on_destroy(self, *_):
        if self._clock_id:
            GLib.source_remove(self._clock_id)
            self._clock_id = 0

    def _show_result(self, success: bool, message: str):
        self.message.set_text(message or ("Done" if success else "Action failed"))
        self.message.get_style_context().remove_class("success")
        self.message.get_style_context().remove_class("error")
        self.message.get_style_context().add_class("success" if success else "error")
        self.message.show()

    def _toggle_task(self, *_):
        reveal = not self.task_revealer.get_reveal_child()
        self.task_revealer.set_reveal_child(reveal)
        if reveal:
            GLib.idle_add(self.task_entry.grab_focus)

    def _send_task(self, *_):
        text = self.task_entry.get_text().strip()

        def done(success, message):
            self._show_result(success, message or ("Task sent" if success else "Task failed"))
            if success:
                self.task_entry.set_text("")
                self.task_revealer.set_reveal_child(False)

        self.service.send_task(self.session.id, text, done)

    def _attach(self, *_):
        self.service.attach(self.session.id)

    def _load_output(self, *_):
        if self.output_revealer.get_reveal_child():
            self.output_revealer.set_reveal_child(False)
            return
        self.output_view.get_buffer().set_text("Loading…")
        self.output_revealer.set_reveal_child(True)

        def done(success, output):
            bounded = output[-12000:] if output else "No output available."
            self.output_view.get_buffer().set_text(bounded if success else f"Output failed: {bounded}")

        self.service.output(self.session.id, done)

    def _start(self, *_):
        self.service.start_session(self.session.id, self._show_result)

    def _restart(self, *_):
        self.service.restart_session(self.session.id, self._show_result)

    def _stop(self, *_):
        if confirm(self, f"Stop {self.session.title}?", "Current agent process will be stopped."):
            self.service.stop_session(self.session.id, self._show_result)


class AgentDeckDashboard(Gtk.Box):
    def __init__(self, service: AgentDeckService):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.set_name("agent-deck-dashboard")
        self.service = service

        heading = Gtk.Label(label="Agent Deck", xalign=0)
        heading.set_name("agent-deck-heading")
        self.summary = Gtk.Label(xalign=0)
        self.summary.set_name("agent-deck-summary")
        refresh = Gtk.Button(label="Refresh")
        refresh.set_name("agent-action-button")
        refresh.connect("clicked", lambda *_: service.refresh())
        open_tui = Gtk.Button(label="Open Agent Deck")
        open_tui.set_name("agent-action-button")
        open_tui.connect("clicked", lambda *_: service.open_tui())
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.pack_start(heading, False, False, 0)
        header.pack_start(self.summary, True, True, 0)
        header.pack_end(open_tui, False, False, 0)
        header.pack_end(refresh, False, False, 0)
        self.pack_start(header, False, False, 0)

        self.cards = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        scroll = Gtk.ScrolledWindow()
        scroll.set_name("agent-dashboard-scroll")
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.cards)
        self.pack_start(scroll, True, True, 0)

        service.connect("snapshot-changed", lambda *_: self.rebuild())
        service.connect("service-error", self._on_error)
        self.rebuild()

    def _on_error(self, _service, message):
        self.summary.set_text(f"Agent Deck unavailable · {message}")

    def rebuild(self):
        for child in self.cards.get_children():
            child.destroy()
        counts = self.service.counts()
        self.summary.set_text(
            f"{counts.get('running', 0)} running · "
            f"{counts.get('waiting', 0)} waiting · "
            f"{counts.get('error', 0)} error"
        )
        sessions = self.service.sorted_sessions()
        if not sessions:
            empty = Gtk.Label(label="No Agent Deck sessions", xalign=0)
            empty.set_name("agent-empty-state")
            self.cards.pack_start(empty, False, False, 0)
        for session in sessions:
            self.cards.pack_start(AgentSessionCard(self.service, session), False, False, 0)
        self.cards.show_all()
