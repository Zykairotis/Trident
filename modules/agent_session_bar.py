from __future__ import annotations

from pathlib import Path
from time import monotonic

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
        self.set_size_request(320, -1)
        self.set_visible(True)
        self.service = service
        self.selected_session_id = ""
        self.selected_tool = ""
        self._scrolling = False
        self._popover_dirty = True
        self._output_cache = {}
        self._reveal_timer = 0
        self._popover_open = False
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
        self.icon_button.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.icon_button.connect("button-press-event", self._on_icon_press)

        self.session_label = Gtk.Label(xalign=0)
        self.session_label.set_name("agent-strip-project")
        self.session_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.session_label.set_max_width_chars(28)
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
        self.strip_events.set_size_request(320, -1)
        self.strip_events.add_events(
            Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK
        )
        self.strip_events.connect("scroll-event", self._on_session_scroll)
        self.strip_events.add(self.strip)
        self.pack_start(self.strip_events, False, False, 0)

        self.popover_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.popover_box.set_name("agent-session-popover")
        self.popover_revealer = Gtk.Revealer()
        self.popover_revealer.set_name("agent-popover-revealer")
        self.popover_revealer.set_transition_type(
            Gtk.RevealerTransitionType.SLIDE_UP
            if data.BAR_POSITION == "Bottom"
            else Gtk.RevealerTransitionType.SLIDE_DOWN
        )
        self.popover_revealer.set_transition_duration(180)
        self.popover_revealer.add(self.popover_box)
        self.popover_revealer.connect(
            "notify::child-revealed", self._on_popover_revealed
        )
        self.dropdown = WaylandWindow(
            name="agent-session-dropdown",
            title="trident-agent-dropdown",
            layer="overlay",
            anchor="top right" if data.BAR_POSITION != "Bottom" else "bottom right",
            exclusivity="none",
            keyboard_mode="on-demand",
            visible=False,
            child=self.popover_revealer,
        )
        if data.GLASS_ENABLED:
            self.dropdown.add_style_class("glass-enabled")
        self.dropdown.set_default_size(560, -1)
        self.dropdown.set_size_request(560, 1)
        self.dropdown.connect("key-press-event", self._on_dropdown_key)

        service.connect("snapshot-changed", lambda *_: self.rebuild())
        service.connect("service-error", lambda *_: self.rebuild())
        service.connect("status-changed", self._follow_status_change)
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

    def rebuild(self, rebuild_popover=True):
        if rebuild_popover:
            self._popover_dirty = True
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
            group = GLib.markup_escape_text(selected.group)
            title = GLib.markup_escape_text(selected.title)
            self.session_label.set_markup(
                f'<span weight="normal">{group}</span>  ›  <b>{title}</b>'
                if selected.group and selected.group != selected.title
                else f"<b>{title}</b>"
            )
            self.session_label.set_tooltip_text(
                f"{selected.group + ' › ' if selected.group and selected.group != selected.title else ''}"
                f"{selected.title} · session {session_index + 1} of {len(sessions)} · "
                "scroll to switch sessions"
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

        if (
            rebuild_popover
            and self.dropdown.get_visible()
            and self.popover_revealer.get_reveal_child()
        ):
            self._build_popover()

    def _set_tool_icon(self, tool):
        image = self._tool_image(tool, 22)
        self.icon_image.set_from_pixbuf(image.get_pixbuf()) if image.get_pixbuf() else self.icon_image.set_from_icon_name(
            "utilities-terminal", Gtk.IconSize.MENU
        )

    @staticmethod
    def _tool_image(tool, size):
        tool_key = TOOL_ALIASES.get(tool.casefold(), tool.casefold())
        icon_path = TOOL_ICON_DIR / f"{tool_key}.svg"
        if icon_path.is_file():
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                str(icon_path), size, size, True
            )
            return Gtk.Image.new_from_pixbuf(pixbuf)
        return Gtk.Image.new_from_icon_name("utilities-terminal", Gtk.IconSize.MENU)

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

    def _follow_status_change(self, _service, event):
        session_id = event.session.id
        if session_id in self.service.sessions:
            self.selected_session_id = session_id
            self.rebuild()

    def _on_icon_press(self, _button, event):
        if event.button != Gdk.BUTTON_PRIMARY:
            return False
        self.toggle_popover()
        return True

    def _open_popover(self, *_):
        if self._popover_open:
            return self._close_dropdown()
        self._popover_open = True
        if self.dropdown.get_visible():
            self.popover_revealer.set_reveal_child(True)
            return True
        if self._popover_dirty:
            self._build_popover()
        self._position_dropdown()
        self.popover_revealer.set_reveal_child(False)
        self.dropdown.show_all()
        self.dropdown.present()
        self.dropdown.grab_focus()
        self._reveal_timer = GLib.timeout_add(30, self._reveal_popover)
        self._show_strip()

    def toggle_popover(self):
        return self._open_popover()

    def _reveal_popover(self):
        self._reveal_timer = 0
        if self._popover_open and self.dropdown.get_visible():
            self.popover_revealer.set_reveal_child(True)
        return False

    def _position_dropdown(self):
        translated = self.icon_button.translate_coordinates(
            self.icon_button.get_toplevel(), 0, 0
        )
        icon_x = translated[0] if translated else 0
        screen_width = Gdk.Screen.get_default().get_width()
        popup_width = 560
        left = max(8, min(icon_x, screen_width - popup_width - 8))
        right = screen_width - left - popup_width
        edge = "bottom" if data.BAR_POSITION == "Bottom" else "top"
        if edge == "top":
            self.dropdown.set_margin(f"2px {right}px 0px 0px")
        else:
            self.dropdown.set_margin(f"0px {right}px 2px 0px")

    def _on_dropdown_key(self, _widget, event):
        if event.keyval == Gdk.KEY_Escape:
            return self._close_dropdown()
        if event.keyval in (Gdk.KEY_Up, Gdk.KEY_KP_Up):
            return self._navigate_popover(-1)
        if event.keyval in (Gdk.KEY_Down, Gdk.KEY_KP_Down):
            return self._navigate_popover(1)
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            session = self.service.sessions.get(self.selected_session_id)
            if session:
                self._attach_session(session.id)
                return True
        return False

    def _navigate_popover(self, step):
        sessions = self._sessions()
        if not sessions:
            return True
        ids = [session.id for session in sessions]
        index = ids.index(self.selected_session_id) if self.selected_session_id in ids else 0
        self.selected_session_id = ids[(index + step) % len(ids)]
        self.rebuild(rebuild_popover=False)
        self._sync_popover_selection()
        return True

    def _sync_popover_selection(self):
        selected_row = None
        for row in getattr(self, "popover_rows", []):
            context = row.get_style_context()
            context.remove_class("selected-project")
            if row.agent_session.id == self.selected_session_id:
                context.add_class("selected-project")
                selected_row = row
        self._popover_dirty = False
        if selected_row:
            GLib.idle_add(self._scroll_to_row, selected_row)

    def _scroll_to_row(self, row):
        adjustment = self.popover_scroll.get_vadjustment()
        allocation = row.get_allocation()
        top = allocation.y
        bottom = top + allocation.height
        if top < adjustment.get_value():
            adjustment.set_value(top)
        elif bottom > adjustment.get_value() + adjustment.get_page_size():
            adjustment.set_value(bottom - adjustment.get_page_size())
        return False

    def _attach_session(self, session_id):
        self.selected_session_id = session_id
        self.rebuild(rebuild_popover=False)
        self.service.attach(session_id)
        self._close_dropdown()

    def _on_row_press(self, _row, event, session_id):
        if event.button != Gdk.BUTTON_PRIMARY:
            return False
        self._attach_session(session_id)
        return True

    def _close_dropdown(self):
        self._popover_open = False
        if self._reveal_timer:
            GLib.source_remove(self._reveal_timer)
            self._reveal_timer = 0
        self.popover_revealer.set_reveal_child(False)
        self._show_strip()
        return True

    def _on_popover_revealed(self, revealer, _property):
        if (
            not self._popover_open
            and not revealer.get_child_revealed()
            and not revealer.get_reveal_child()
        ):
            self.dropdown.hide()

    def _build_popover(self):
        self._popover_dirty = False
        for child in self.popover_box.get_children():
            child.destroy()

        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        rows.set_name("agent-table-rows")
        sessions = self._sessions()
        for session in sessions:
            rows.pack_start(self._session_row(session), False, False, 0)
        if not sessions:
            empty = Gtk.Label(label="No Agent Deck sessions", xalign=0)
            empty.set_name("agent-empty-state")
            rows.pack_start(empty, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_name("agent-popover-scroll")
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_size_request(530, min(300, max(74, len(sessions) * 54)))
        scroll.add(rows)
        self.popover_rows = rows.get_children()
        self.popover_scroll = scroll
        self.popover_box.pack_start(scroll, True, True, 0)
        self.popover_box.show_all()

        # Opening this popover is explicit demand; enrich last-output cells once.
        for row in rows.get_children():
            session = getattr(row, "agent_session", None)
            output_label = getattr(row, "output_label", None)
            cached = self._output_cache.get(session.id) if session else None
            if cached and monotonic() - cached[0] < 15:
                self._set_output(output_label, cached[1], cached[2])
            elif session and output_label:
                self.service.output(
                    session.id,
                    lambda success, output, session_id=session.id, label=output_label: self._cache_output(
                        session_id, label, success, output
                    ),
                )

    @staticmethod
    def _column(text, width=None):
        label = Gtk.Label(label=text, xalign=0)
        if width is not None:
            label.set_width_chars(width)
            label.set_max_width_chars(width)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        return label

    def _session_row(self, session):
        row = Gtk.EventBox()
        row.set_name("agent-table-row")
        row.set_visible_window(False)
        row.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        row.connect("button-press-event", self._on_row_press, session.id)
        row.get_style_context().add_class(f"status-{session.status}")
        if session.id == self.selected_session_id:
            row.get_style_context().add_class("selected-project")
        row.agent_session = session

        cursor = Gtk.Label(label="›")
        cursor.set_name("agent-row-cursor")

        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        output = self._column("Loading…")
        output.set_name("agent-row-output")
        output.set_tooltip_text(display_path(session.path))
        row.output_label = output
        path = self._column(display_path(session.path))
        path.set_name("agent-row-path")
        details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        details.pack_start(output, False, False, 0)
        details.pack_start(path, False, False, 0)
        status = self._column(STATUS_LABELS.get(session.status, session.status.title()), 13)
        status.set_name("agent-table-status")
        status_dot = Gtk.Label(label="●")
        status_dot.set_name("agent-row-status-dot")
        status_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        status_line.pack_start(status_dot, False, False, 0)
        status_line.pack_start(status, False, False, 0)
        tool_badge = Gtk.Box()
        tool_badge.set_name("agent-row-tool-badge")
        tool_icon = self._tool_image(session.tool, 20)
        tool_icon.set_name("agent-row-tool-icon")
        tool_badge.pack_start(tool_icon, False, False, 0)
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        side.set_halign(Gtk.Align.END)
        side.pack_start(status_line, False, False, 0)
        side.pack_start(tool_badge, False, False, 0)

        content.pack_start(cursor, False, False, 0)
        content.pack_start(details, True, True, 0)
        content.pack_end(side, False, False, 0)
        row.add(content)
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

    def _cache_output(self, session_id, label, success, output):
        self._output_cache[session_id] = (monotonic(), success, output)
        self._set_output(label, success, output)
