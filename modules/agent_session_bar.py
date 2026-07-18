from __future__ import annotations

from pathlib import Path

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

import config.data as data
from modules.agent_deck import STATUS_LABELS, display_path
from services.agent_deck import AgentDeckService
from widgets.wayland import WaylandWindow


TOOL_ICON_DIR = Path(__file__).resolve().parent.parent / "assets" / "agent-tools"
TOOL_ALIASES = {
    "claude-code": "claude",
    "cursor-agent": "cursor",
    "gemini-cli": "gemini",
    "hermes-agent": "hermes",
    "open-code": "opencode",
}


class AgentSessionBar(Gtk.Box):
    """One persistent bar summary; only its tool icon opens the local popover."""

    def __init__(self, service: AgentDeckService):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL)
        self.set_name("agent-session-lane")
        self.set_hexpand(False)
        self.set_halign(Gtk.Align.CENTER)
        # Fabric's CenterBox can collapse expanding end children to 1px.
        # Keep compact strip's real GTK request independent from CSS sizing.
        self.set_size_request(256, -1)
        self.set_visible(True)
        self.service = service
        self.selected_session_id = ""
        self.selected_tool = ""
        self._scrolling = False
        self.counter_style = getattr(
            data, "AGENT_DECK_COUNTER_STYLE", "horizontal"
        )

        self.strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.strip.set_name("agent-session-strip")
        self.strip.set_halign(Gtk.Align.CENTER)

        self.icon_button = Gtk.Button()
        self.icon_button.set_name("agent-strip-icon")
        self.icon_image = Gtk.Image.new_from_icon_name(
            "utilities-terminal", Gtk.IconSize.MENU
        )
        self.icon_image.set_name("agent-tool-icon")
        self.icon_button.add(self.icon_image)
        self.icon_button.set_tooltip_text("Show Agent Deck sessions")
        self.icon_button.connect("clicked", self._open_popover)

        self.session_label = Gtk.Label(xalign=0.5)
        self.session_label.set_name("agent-strip-project")
        self.session_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.session_label.set_max_width_chars(18)
        self.session_label.add_events(
            Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK
        )
        self.session_label.connect("scroll-event", self._on_session_scroll)

        self.running_count = self._counter("running")
        self.waiting_count = self._counter("waiting")
        self.done_count = self._counter("done")
        self.attention_count = self._counter("attention")
        counter_orientation = (
            Gtk.Orientation.VERTICAL
            if self.counter_style == "vertical"
            else Gtk.Orientation.HORIZONTAL
        )
        self.counters = Gtk.Box(
            orientation=counter_orientation,
            spacing=4 if self.counter_style == "pills" else 3,
        )
        self.counters.set_name("agent-strip-counters")
        self.counters.get_style_context().add_class(
            f"counter-style-{self.counter_style}"
        )
        self.counters.add_events(
            Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK
        )
        self.counters.connect("scroll-event", self._on_session_scroll)
        if self.counter_style == "attention":
            self.counters.pack_start(self.attention_count, False, False, 0)
        else:
            self.counters.pack_start(self.running_count, False, False, 0)
            self.counters.pack_start(self.waiting_count, False, False, 0)
            self.counters.pack_start(self.done_count, False, False, 0)

        self.strip.pack_start(self.icon_button, False, False, 0)
        self.strip.pack_start(self.session_label, True, True, 0)
        self.strip.pack_end(self.counters, False, False, 0)
        self.strip_events = Gtk.EventBox()
        self.strip_events.set_name("agent-strip-events")
        self.strip_events.set_visible_window(False)
        self.strip_events.set_size_request(256, -1)
        self.strip_events.add_events(
            Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK
        )
        self.strip_events.connect("scroll-event", self._on_session_scroll)
        self.strip_events.add(self.strip)
        self.pack_start(self.strip_events, False, False, 0)

        self.popover_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.popover_box.set_name("agent-session-popover")
        self.dropdown = WaylandWindow(
            name="agent-session-dropdown",
            title="trident-agent-dropdown",
            layer="overlay",
            anchor="top right" if data.BAR_POSITION != "Bottom" else "bottom right",
            exclusivity="none",
            keyboard_mode="on-demand",
            visible=False,
            child=self.popover_box,
        )
        if data.GLASS_ENABLED:
            self.dropdown.add_style_class("glass-enabled")
        self.dropdown.set_default_size(640, -1)
        self.dropdown.connect("key-press-event", self._on_dropdown_key)

        service.connect("snapshot-changed", lambda *_: self.rebuild())
        service.connect("service-error", lambda *_: self.rebuild())
        self.rebuild()

    def _show_strip(self):
        self.set_visible(True)
        self.strip_events.show_all()
        self.icon_button.show()

    @staticmethod
    def _counter(kind):
        label = Gtk.Label()
        label.set_name(f"agent-count-{kind}")
        return label

    def rebuild(self):
        sessions = self._sessions()

        if sessions:
            ids = [session.id for session in sessions]
            if self.selected_session_id not in ids:
                self.selected_session_id = ids[0]
            session_index = ids.index(self.selected_session_id)
            selected = sessions[session_index]
            group_sessions = [
                session for session in sessions if session.group == selected.group
            ]
            counts = self._session_counts(group_sessions)
            running = counts["running"]
            waiting = counts["waiting"]
            done = counts["done"]
            self.session_label.set_text(f"{selected.title} · {running} running")
            self.session_label.set_tooltip_text(
                f"Session {session_index + 1} of {len(sessions)} · "
                f"group: {selected.group or 'Ungrouped'} · scroll to switch sessions"
            )
            self._set_tool_icon(selected.tool)
            self.selected_tool = TOOL_ALIASES.get(
                selected.tool.casefold(), selected.tool.casefold()
            )
            self.icon_button.set_tooltip_text(
                f"{selected.tool.title()} · open Agent Deck sessions"
            )
        else:
            running = waiting = done = 0
            self.selected_session_id = ""
            self.selected_tool = ""
            self.session_label.set_text("No Agent Deck sessions")
            self.session_label.set_tooltip_text("Scroll to switch sessions")
            self._set_tool_icon("")

        self.running_count.set_text(str(running))
        self.waiting_count.set_text(str(waiting))
        self.done_count.set_text(str(done))
        attention = waiting + done
        self.attention_count.set_text(str(attention))
        attention_context = self.attention_count.get_style_context()
        attention_context.remove_class("has-error")
        attention_context.remove_class("has-warning")
        attention_context.remove_class("is-clear")
        attention_context.add_class(
            "has-error" if done else "has-warning" if waiting else "is-clear"
        )
        self.counters.set_tooltip_text(
            f"{running} running · {waiting} waiting · {done} done/error"
        )
        self._show_strip()

        if self.dropdown.get_visible():
            self._build_popover()

    def _set_tool_icon(self, tool):
        tool_key = TOOL_ALIASES.get(tool.casefold(), tool.casefold())
        icon_path = TOOL_ICON_DIR / f"{tool_key}.svg"
        if icon_path.is_file():
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                str(icon_path), 22, 22, True
            )
            self.icon_image.set_from_pixbuf(pixbuf)
        else:
            self.icon_image.set_from_icon_name("utilities-terminal", Gtk.IconSize.MENU)

    def _sessions(self):
        """Preserve Agent Deck CLI order; each returned item is one session."""
        return list(self.service.sessions.values())

    @staticmethod
    def _session_counts(sessions):
        statuses = [session.status for session in sessions]
        return {
            "running": statuses.count("running"),
            "waiting": sum(
                statuses.count(status)
                for status in ("waiting", "approval_required", "rate_limited")
            ),
            "done": sum(
                statuses.count(status) for status in ("error", "stopped", "idle")
            ),
        }

    def _on_session_scroll(self, _widget, event):
        if self._scrolling:
            return True
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            step = -1 if event.delta_y < -0.1 else 1 if event.delta_y > 0.1 else 0
        elif event.direction == Gdk.ScrollDirection.UP:
            step = -1
        elif event.direction == Gdk.ScrollDirection.DOWN:
            step = 1
        else:
            step = 0
        if not step:
            return False
        self._select_session(step)
        self._scrolling = True
        GLib.timeout_add(180, self._reset_scrolling)
        return True

    def _select_session(self, step):
        sessions = self._sessions()
        if len(sessions) < 2:
            return
        ids = [session.id for session in sessions]
        current = ids.index(self.selected_session_id) if self.selected_session_id in ids else 0
        self.selected_session_id = ids[(current + step) % len(ids)]
        self.rebuild()

    def _reset_scrolling(self):
        self._scrolling = False
        return False

    def _open_popover(self, *_):
        self._build_popover()
        self._position_dropdown()
        self.dropdown.show_all()
        self.dropdown.present()
        self.dropdown.grab_focus()
        self._show_strip()

    def _position_dropdown(self):
        strip_x = 0
        widget = self.strip
        while widget is not None and widget != widget.get_toplevel():
            strip_x += widget.get_allocation().x
            widget = widget.get_parent()
        strip_right = strip_x + self.strip.get_allocated_width()
        screen_width = Gdk.Screen.get_default().get_width()
        right = max(8, screen_width - strip_right)
        edge = "bottom" if data.BAR_POSITION == "Bottom" else "top"
        gap = 10
        if edge == "top":
            self.dropdown.set_margin(f"{gap}px {right}px 0px 0px")
        else:
            self.dropdown.set_margin(f"0px {right}px {gap}px 0px")

    def _on_dropdown_key(self, _widget, event):
        if event.keyval == Gdk.KEY_Escape:
            return self._close_dropdown()
        return False

    def _close_dropdown(self):
        self.dropdown.hide()
        self._show_strip()
        return True

    def _build_popover(self):
        for child in self.popover_box.get_children():
            child.destroy()

        counts = self.service.counts()
        selected_name = self._selected_session_name()
        title = Gtk.Label(
            label=f"Agent Deck · {selected_name}" if selected_name else "Agent Deck sessions",
            xalign=0,
        )
        title.set_name("agent-deck-heading")
        summary = Gtk.Label(
            label=(
                f"{counts.get('running', 0)} running · "
                f"{counts.get('waiting', 0)} waiting · "
                f"{counts.get('error', 0)} error"
            ),
            xalign=0,
        )
        summary.set_name("agent-deck-summary")
        refresh = Gtk.Button(label="↻")
        refresh.set_name("agent-popover-icon-button")
        refresh.connect("clicked", lambda *_: self.service.refresh())
        close = Gtk.Button(label="×")
        close.set_name("agent-popover-icon-button")
        close.connect("clicked", lambda *_: self._close_dropdown())
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        header.pack_start(title, False, False, 0)
        header.pack_start(summary, True, True, 0)
        header.pack_end(close, False, False, 0)
        header.pack_end(refresh, False, False, 0)
        self.popover_box.pack_start(header, False, False, 0)

        headings = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        headings.set_name("agent-table-header")
        headings.pack_start(self._column("Project / agent", 18), True, True, 0)
        headings.pack_start(self._column("Recent output", 25), True, True, 0)
        headings.pack_start(self._column("Tool", 10), False, False, 0)
        headings.pack_start(self._column("Status", 9), False, False, 0)
        self.popover_box.pack_start(headings, False, False, 0)

        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        rows.set_name("agent-table-rows")
        sessions = self._sessions()
        sessions.sort(key=lambda session: session.id != self.selected_session_id)
        for session in sessions:
            rows.pack_start(self._session_row(session), False, False, 0)
        if not sessions:
            empty = Gtk.Label(label="No Agent Deck sessions", xalign=0)
            empty.set_name("agent-empty-state")
            rows.pack_start(empty, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_name("agent-popover-scroll")
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_size_request(610, min(360, max(82, len(sessions) * 54)))
        scroll.add(rows)
        self.popover_box.pack_start(scroll, True, True, 0)
        self.popover_box.show_all()

        # Opening this popover is explicit demand; enrich last-output cells once.
        for row in rows.get_children():
            session = getattr(row, "agent_session", None)
            output_label = getattr(row, "output_label", None)
            if session and output_label:
                self.service.output(
                    session.id,
                    lambda success, output, label=output_label: self._set_output(
                        label, success, output
                    ),
                )

    @staticmethod
    def _column(text, width):
        label = Gtk.Label(label=text, xalign=0)
        label.set_width_chars(width)
        label.set_max_width_chars(width)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        return label

    def _session_row(self, session):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_name("agent-table-row")
        row.get_style_context().add_class(f"status-{session.status}")
        if session.id == self.selected_session_id:
            row.get_style_context().add_class("selected-project")
        row.agent_session = session

        identity = self._column(session.title, 18)
        identity.set_tooltip_text(display_path(session.path))
        output = self._column("Loading…", 25)
        row.output_label = output
        tool = self._column(session.tool.title(), 10)
        status = self._column(STATUS_LABELS.get(session.status, session.status.title()), 9)
        status.set_name("agent-table-status")
        attach = Gtk.Button(label="Attach")
        attach.set_name("agent-row-action")
        attach.connect("clicked", lambda *_: self.service.attach(session.id))

        row.pack_start(identity, True, True, 0)
        row.pack_start(output, True, True, 0)
        row.pack_start(tool, False, False, 0)
        row.pack_start(status, False, False, 0)
        row.pack_end(attach, False, False, 0)
        return row

    def _selected_session_name(self):
        for session in self._sessions():
            if session.id == self.selected_session_id:
                return session.title
        return ""

    @staticmethod
    def _set_output(label, success, output):
        text = " ".join((output or "No output").split())
        label.set_text(text[:180] if success else "Output unavailable")
