import json
import os
import sqlite3
import subprocess
from pathlib import Path

import cairo
import gi
from fabric.widgets.box import Box
from fabric.widgets.centerbox import CenterBox
from fabric.widgets.label import Label
from fabric.widgets.scrolledwindow import ScrolledWindow

import config.data as data
import modules.icons as icons

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, GObject, Gtk, Pango


# ---------------------------------------------------------------------------
# Persistence (SQLite)
# ---------------------------------------------------------------------------

DB_PATH = Path(os.path.expanduser("~/.config/trident/kanban.db"))
LEGACY_JSON = Path(os.path.expanduser("~/.kanban.json"))
DEFAULT_COLUMNS = ["To Do", "In Progress", "Done"]
MASK_CHAR = "•"


class KanbanStore:
    """SQLite-backed board store. Full-board writes run in a transaction."""

    def __init__(self, path: Path = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._maybe_migrate_json()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self):
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS columns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    position INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    column_id INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    hidden INTEGER NOT NULL DEFAULT 0,
                    position INTEGER NOT NULL,
                    FOREIGN KEY (column_id) REFERENCES columns(id) ON DELETE CASCADE
                );
                """
            )
            # Seed defaults only when the board is empty.
            count = conn.execute("SELECT COUNT(*) FROM columns").fetchone()[0]
            if count == 0:
                for i, title in enumerate(DEFAULT_COLUMNS):
                    conn.execute(
                        "INSERT INTO columns (title, position) VALUES (?, ?)",
                        (title, i),
                    )

    def _maybe_migrate_json(self):
        if not LEGACY_JSON.exists():
            return
        with self._connect() as conn:
            note_count = conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
            if note_count > 0:
                return
            try:
                with open(LEGACY_JSON, "r") as f:
                    state = json.load(f)
            except Exception as e:
                print(f"[kanban] legacy JSON read failed: {e}")
                return
            columns = state.get("columns") or []
            if not columns:
                return
            # Replace seed columns with migrated data.
            conn.execute("DELETE FROM notes")
            conn.execute("DELETE FROM columns")
            for i, col in enumerate(columns):
                title = col.get("title") or f"Column {i + 1}"
                cur = conn.execute(
                    "INSERT INTO columns (title, position) VALUES (?, ?)",
                    (title, i),
                )
                col_id = cur.lastrowid
                for j, note in enumerate(col.get("notes") or []):
                    if isinstance(note, dict):
                        text = note.get("text", "")
                        hidden = 1 if note.get("hidden") else 0
                    else:
                        text = str(note)
                        hidden = 0
                    if not text:
                        continue
                    conn.execute(
                        "INSERT INTO notes (column_id, text, hidden, position) "
                        "VALUES (?, ?, ?, ?)",
                        (col_id, text, hidden, j),
                    )
            try:
                LEGACY_JSON.rename(LEGACY_JSON.with_suffix(".json.bak"))
            except Exception:
                pass
            print("[kanban] migrated ~/.kanban.json → SQLite")

    def load_board(self) -> list[dict]:
        """Return [{title, notes: [{text, hidden}]}, ...] ordered by position."""
        with self._connect() as conn:
            cols = conn.execute(
                "SELECT id, title FROM columns ORDER BY position ASC, id ASC"
            ).fetchall()
            board = []
            for col in cols:
                notes = conn.execute(
                    "SELECT text, hidden FROM notes "
                    "WHERE column_id = ? ORDER BY position ASC, id ASC",
                    (col["id"],),
                ).fetchall()
                board.append(
                    {
                        "title": col["title"],
                        "notes": [
                            {"text": n["text"], "hidden": bool(n["hidden"])}
                            for n in notes
                        ],
                    }
                )
            return board

    def save_board(self, board: list[dict]):
        """Atomically replace the full board. Never leave an empty mid-state on disk."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("DELETE FROM notes")
                conn.execute("DELETE FROM columns")
                for i, col in enumerate(board):
                    cur = conn.execute(
                        "INSERT INTO columns (title, position) VALUES (?, ?)",
                        (col["title"], i),
                    )
                    col_id = cur.lastrowid
                    for j, note in enumerate(col.get("notes") or []):
                        text = note.get("text", "") if isinstance(note, dict) else str(note)
                        if not text:
                            continue
                        hidden = (
                            1
                            if isinstance(note, dict) and note.get("hidden")
                            else 0
                        )
                        conn.execute(
                            "INSERT INTO notes (column_id, text, hidden, position) "
                            "VALUES (?, ?, ?, ?)",
                            (col_id, text, hidden, j),
                        )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def createSurfaceFromWidget(widget: Gtk.Widget) -> cairo.ImageSurface:
    alloc = widget.get_allocation()
    surface = cairo.ImageSurface(
        cairo.Format.ARGB32, max(1, alloc.width), max(1, alloc.height)
    )
    cr = cairo.Context(surface)
    cr.set_source_rgba(0, 0, 0, 0)
    cr.rectangle(0, 0, alloc.width, alloc.height)
    cr.fill()
    widget.draw(cr)
    return surface


def copy_to_clipboard(text: str) -> bool:
    try:
        subprocess.run(["wl-copy"], input=text.encode("utf-8"), check=True)
        return True
    except Exception as e:
        print(f"[kanban] clipboard copy failed: {e}")
        return False


def mask_text(text: str) -> str:
    if not text:
        return ""
    # Keep line structure so multi-line secrets still look like content.
    return "\n".join(MASK_CHAR * max(4, min(len(line), 24)) for line in text.split("\n"))


def _event_has_shift() -> bool:
    event = Gtk.get_current_event()
    if event is None:
        return False
    try:
        state = event.get_state() if hasattr(event, "get_state") else event.state
        return bool(state & Gdk.ModifierType.SHIFT_MASK)
    except Exception:
        return False


class EditorScrolledWindow(ScrolledWindow):
    """Keep TextView content width out of the editor's parent requisition.

    Gtk.TextView can briefly report the current unwrapped line as its minimum
    width while its layout is being updated.  GtkScrolledWindow's propagation
    flags only affect the natural request, so explicitly make the editor
    scroller a width-request boundary.  It still receives and allocates all
    horizontal space given to it by the Kanban column.
    """

    def do_get_preferred_width(self):
        return 1, 1

    def do_get_preferred_width_for_height(self, _height):
        return 1, 1


# ---------------------------------------------------------------------------
# Inline editor
# ---------------------------------------------------------------------------

class InlineEditor(Gtk.Box):
    __gsignals__ = {
        "confirmed": (GObject.SignalFlags.RUN_LAST, None, (str,)),
        "canceled": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self, initial_text="", hidden=False):
        super().__init__(name="inline-editor", spacing=4)
        self.hidden = bool(hidden)

        self.text_view = Gtk.TextView()
        self.text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.text_view.set_size_request(1, -1)
        self.text_view.set_can_focus(True)
        self.text_view.set_editable(True)
        self.text_view.set_cursor_visible(True)
        self.text_view.set_accepts_tab(False)
        self.text_view.set_border_window_size(Gtk.TextWindowType.LEFT, 0)

        buffer = self.text_view.get_buffer()
        buffer.set_text(initial_text)
        buffer.connect("changed", self.on_buffer_changed)

        self.text_view.connect("key-press-event", self.on_key_press)
        self._map_handler_id = self.text_view.connect("map", self.on_text_view_mapped)

        self.eye_btn = Gtk.Button(
            name="kanban-btn",
            child=Label(
                name="kanban-btn-label",
                markup=icons.eye_off if self.hidden else icons.eye,
            ),
        )
        self.eye_btn.set_tooltip_text("Hide / show content")
        self.eye_btn.set_size_request(36, 36)
        self.eye_btn.set_valign(Gtk.Align.CENTER)
        self.eye_btn.connect("clicked", self.on_toggle_hidden)
        self.eye_btn.get_style_context().add_class("flat")

        confirm_btn = Gtk.Button(
            name="kanban-btn",
            child=Label(name="kanban-btn-label", markup=icons.accept),
        )
        confirm_btn.set_size_request(36, 36)
        confirm_btn.set_valign(Gtk.Align.CENTER)
        confirm_btn.connect("clicked", self.on_confirm)
        confirm_btn.get_style_context().add_class("flat")

        cancel_btn = Gtk.Button(
            name="kanban-btn",
            child=Label(name="kanban-btn-neg", markup=icons.cancel),
        )
        cancel_btn.set_size_request(36, 36)
        cancel_btn.set_valign(Gtk.Align.CENTER)
        cancel_btn.connect("clicked", self.on_cancel)
        cancel_btn.get_style_context().add_class("flat")

        sw = EditorScrolledWindow(
            name="scrolled-window", propagate_height=False, propagate_width=False
        )
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.set_propagate_natural_width(False)
        sw.set_propagate_natural_height(False)
        sw.set_min_content_height(36)
        sw.set_size_request(1, 56)
        sw.add(self.text_view)

        self.mask_label = Gtk.Label()
        self.mask_label.set_xalign(0.0)
        self.mask_label.set_can_focus(False)
        self.mask_label.set_sensitive(False)
        self.mask_label.get_style_context().add_class("kanban-secret")

        self.content_overlay = Gtk.Overlay()
        self.content_overlay.add(sw)
        self.content_overlay.add_overlay(self.mask_label)
        self.content_overlay.set_overlay_pass_through(self.mask_label, True)

        self.button_box = Box(
            children=[self.eye_btn, confirm_btn, cancel_btn], spacing=4
        )

        self.pack_start(self.content_overlay, True, True, 0)
        self.pack_start(self.button_box, False, False, 0)
        self._apply_visibility()
        self.show_all()

    def on_text_view_mapped(self, text_view):
        text_view.disconnect(self._map_handler_id)
        self._map_handler_id = None
        text_view.grab_focus()
        buffer = text_view.get_buffer()
        buffer.place_cursor(buffer.get_end_iter())

    def get_text(self) -> str:
        buffer = self.text_view.get_buffer()
        start, end = buffer.get_bounds()
        return buffer.get_text(start, end, True).strip()

    def on_toggle_hidden(self, _btn):
        self.hidden = not self.hidden
        child = self.eye_btn.get_child()
        if child:
            child.set_markup(icons.eye_off if self.hidden else icons.eye)
        self._apply_visibility()

    def _apply_visibility(self):
        self.text_view.set_opacity(0 if self.hidden else 1)
        self.mask_label.set_visible(self.hidden)
        self.update_mask()
        self.text_view.grab_focus()

    def on_buffer_changed(self, _buffer):
        if self.hidden:
            self.update_mask()

    def update_mask(self):
        length = len(self.get_text())
        self.mask_label.set_text("*" * min(length, 13) + ("..." if length > 13 else ""))

    def on_confirm(self, _widget):
        text = self.get_text()
        if text:
            self.emit("confirmed", text)
        else:
            self.emit("canceled")

    def on_cancel(self, _widget):
        self.emit("canceled")

    def on_key_press(self, _widget, event):
        if event.keyval == Gdk.KEY_Escape:
            self.emit("canceled")
            return True

        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            state = event.get_state()
            if state & Gdk.ModifierType.SHIFT_MASK:
                buffer = self.text_view.get_buffer()
                cursor_iter = buffer.get_iter_at_mark(buffer.get_insert())
                buffer.insert(cursor_iter, "\n")
                return True
            self.on_confirm(_widget)
            return True
        return False


# ---------------------------------------------------------------------------
# Note card
# ---------------------------------------------------------------------------

class KanbanNote(Gtk.EventBox):
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self, text, hidden=False, notch=None):
        super().__init__()
        self.text = text
        self.hidden = bool(hidden)
        self.notch = notch
        self._drag_armed = False

        self.setup_ui()
        self.setup_dnd()
        self.connect("button-press-event", self.on_button_press)

    def setup_ui(self):
        self.box = Gtk.Box(name="kanban-note", spacing=4)
        self.label = Gtk.Label(label="")
        self.label.set_line_wrap(True)
        # Gtk.TextView uses Gtk.WrapMode, but Gtk.Label uses Pango.WrapMode.
        # Passing Gtk.WrapMode.WORD_CHAR here has a different enum value and
        # leaves long tokens effectively unwrapped, allowing their full width
        # to propagate through the columns and enlarge the entire notch.
        self.label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.label.set_max_width_chars(30)
        self.label.set_xalign(0.0)
        self.label.set_hexpand(True)

        self.eye_btn = Gtk.Button(
            name="kanban-btn",
            child=Label(name="kanban-btn-label", markup=icons.eye),
        )
        self.eye_btn.set_tooltip_text("Show / hide content")
        self.eye_btn.connect("clicked", self.on_eye_clicked)
        self.eye_btn.get_style_context().add_class("flat")

        self.copy_btn = Gtk.Button(
            name="kanban-btn",
            child=Label(name="kanban-btn-label", markup=icons.copy),
        )
        self.copy_btn.set_tooltip_text(
            "Copy  ·  Shift+click: paste into last active window"
        )
        self.copy_btn.connect("clicked", self.on_copy_clicked)
        self.copy_btn.get_style_context().add_class("flat")

        self.delete_btn = Gtk.Button(
            name="kanban-btn",
            child=Label(name="kanban-btn-neg", markup=icons.trash),
        )
        self.delete_btn.connect("clicked", self.on_delete_clicked)
        self.delete_btn.get_style_context().add_class("flat")

        actions = Gtk.Box(spacing=2)
        actions.pack_start(self.eye_btn, False, False, 0)
        actions.pack_start(self.copy_btn, False, False, 0)
        actions.pack_start(self.delete_btn, False, False, 0)

        self.box.pack_start(self.label, True, True, 0)
        self.box.pack_start(actions, False, False, 0)
        self.add(self.box)
        self.refresh_label()
        self.show_all()

    def refresh_label(self):
        if self.hidden:
            self.label.set_text(mask_text(self.text))
            self.label.get_style_context().add_class("kanban-masked")
            child = self.eye_btn.get_child()
            if child:
                child.set_markup(icons.eye_off)
        else:
            self.label.set_text(self.text)
            self.label.get_style_context().remove_class("kanban-masked")
            child = self.eye_btn.get_child()
            if child:
                child.set_markup(icons.eye)

    def setup_dnd(self):
        self.drag_source_set(
            Gdk.ModifierType.BUTTON1_MASK,
            [Gtk.TargetEntry.new("UTF8_STRING", Gtk.TargetFlags.SAME_APP, 0)],
            Gdk.DragAction.MOVE,
        )
        self.connect("drag-data-get", self.on_drag_data_get)
        self.connect("drag-data-delete", self.on_drag_data_delete)
        self.connect("drag-begin", self.on_drag_begin)

    def on_button_press(self, _widget, event):
        # Action buttons handle their own clicks; ignore those targets.
        if event.type == Gdk.EventType._2BUTTON_PRESS and event.button == 1:
            self.start_edit()
            return True
        # Allow single-click to start drag (default), don't swallow everything.
        return False

    def on_drag_begin(self, _widget, context):
        surface = createSurfaceFromWidget(self)
        Gtk.drag_set_icon_surface(context, surface)

    def on_drag_data_get(self, _widget, _drag_context, data, _info, _time):
        # Always transfer real content, even when masked on screen.
        data.set_text(self.text, -1)

    def on_drag_data_delete(self, _widget, _drag_context):
        parent = self.get_parent()
        if parent:
            parent.destroy()

    def on_delete_clicked(self, _button):
        parent = self.get_parent()
        if parent:
            parent.destroy()

    def on_eye_clicked(self, _button):
        self.hidden = not self.hidden
        self.refresh_label()
        self.emit("changed")

    def on_copy_clicked(self, _button):
        if _event_has_shift():
            self.paste_to_last_window()
        else:
            copy_to_clipboard(self.text)

    def paste_to_last_window(self):
        """Copy text, release exclusive keyboard, Ctrl+V into last client window."""
        if not copy_to_clipboard(self.text):
            return

        notch = self.notch
        if notch is not None:
            try:
                notch.set_keyboard_mode("none")
            except Exception:
                pass

        def _paste():
            try:
                # Prefer wtype (Wayland). Fallback to ydotool.
                r = subprocess.run(
                    ["wtype", "-M", "ctrl", "-k", "v", "-m", "ctrl"],
                    capture_output=True,
                    timeout=2,
                )
                if r.returncode != 0:
                    subprocess.run(
                        [
                            "ydotool",
                            "key",
                            "29:1",
                            "47:1",
                            "47:0",
                            "29:0",
                        ],
                        capture_output=True,
                        timeout=2,
                    )
            except Exception as e:
                print(f"[kanban] paste to last window failed: {e}")
            finally:
                if notch is not None:
                    try:
                        notch.set_keyboard_mode("on-demand")
                    except Exception:
                        pass
            return False

        GLib.timeout_add(120, _paste)

    def start_edit(self):
        row = self.get_parent()
        if row is None:
            return
        editor = InlineEditor(self.text, hidden=self.hidden)

        def on_confirmed(editor, text):
            self.text = text
            self.hidden = editor.hidden
            self.refresh_label()
            row.remove(editor)
            row.add(self)
            row.show_all()
            self.emit("changed")

        def on_canceled(editor):
            row.remove(editor)
            row.add(self)
            row.show_all()

        editor.connect("confirmed", on_confirmed)
        editor.connect("canceled", on_canceled)

        row.remove(self)
        row.add(editor)
        row.show_all()


# ---------------------------------------------------------------------------
# Column
# ---------------------------------------------------------------------------

class KanbanColumn(Gtk.Frame):
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self, title, notch=None):
        super().__init__(name="kanban-column")
        self.title = title
        self.notch = notch
        self._suppress_changed = False
        self.setup_ui()
        self.setup_dnd()
        self.set_hexpand(True)
        self.set_vexpand(True)

    def setup_ui(self):
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.NONE)

        self.add_btn = Gtk.Button(
            name="kanban-btn-add",
            child=Label(name="kanban-btn-label", markup=icons.add),
        )
        self.add_btn.set_tooltip_text("Add note")
        self.add_btn.connect("clicked", self.on_add_clicked)

        # Editable title: click to rename.
        self.title_label = Gtk.Label(name="column-header", label=self.title)
        self.title_label.set_tooltip_text("Click to rename column")
        self.title_event = Gtk.EventBox()
        self.title_event.add(self.title_label)
        self.title_event.connect("button-press-event", self.on_title_press)

        self.title_entry = Gtk.Entry(name="column-header-entry")
        self.title_entry.set_text(self.title)
        self.title_entry.connect("activate", self.on_title_entry_activate)
        self.title_entry.connect("focus-out-event", self.on_title_entry_focus_out)
        self.title_entry.connect("key-press-event", self.on_title_entry_key)
        self.title_entry.set_no_show_all(True)
        self.title_entry.hide()

        self.title_stack = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.title_stack.pack_start(self.title_event, True, True, 0)
        self.title_stack.pack_start(self.title_entry, True, True, 0)

        header = CenterBox(
            name="kanban-header",
            center_children=[self.title_stack],
            end_children=[self.add_btn],
        )
        self.box.pack_start(header, False, False, 0)

        self.scroller = ScrolledWindow(
            name="scrolled-window", propagate_height=False, propagate_width=False
        )
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.add(self.listbox)
        self.scroller.set_vexpand(True)

        self.box.pack_start(self.scroller, True, True, 0)
        self.add(self.box)
        self.show_all()
        self.title_entry.hide()

    # ----- title editing -----

    def on_title_press(self, _widget, event):
        if event.button == 1:
            self.begin_title_edit()
            return True
        return False

    def begin_title_edit(self):
        self.title_entry.set_text(self.title)
        self.title_event.hide()
        self.title_entry.show()
        self.title_entry.grab_focus()
        self.title_entry.select_region(0, -1)

    def finish_title_edit(self, commit=True):
        if not self.title_entry.get_visible():
            return
        if commit:
            new_title = self.title_entry.get_text().strip()
            if new_title and new_title != self.title:
                self.title = new_title
                self.title_label.set_text(self.title)
                self.emit("changed")
            else:
                self.title_entry.set_text(self.title)
        else:
            self.title_entry.set_text(self.title)
        self.title_entry.hide()
        self.title_event.show()

    def on_title_entry_activate(self, _entry):
        self.finish_title_edit(commit=True)

    def on_title_entry_focus_out(self, _entry, _event):
        # Defer so activate can run first without double-commit.
        GLib.idle_add(lambda: (self.finish_title_edit(commit=True), False)[1])
        return False

    def on_title_entry_key(self, _entry, event):
        if event.keyval == Gdk.KEY_Escape:
            self.finish_title_edit(commit=False)
            return True
        return False

    # ----- dnd -----

    def setup_dnd(self):
        self.listbox.drag_dest_set(
            Gtk.DestDefaults.ALL,
            [Gtk.TargetEntry.new("UTF8_STRING", Gtk.TargetFlags.SAME_APP, 0)],
            Gdk.DragAction.MOVE,
        )
        self.listbox.connect("drag-data-received", self.on_drag_data_received)
        self.listbox.connect("drag-motion", self.on_drag_motion)
        self.listbox.connect("drag-leave", self.on_drag_leave)

    def create_row(self, child):
        row = Gtk.ListBoxRow(name="kanban-row")
        row.set_activatable(False)
        row.set_selectable(False)
        row.set_can_focus(False)
        row.add(child)
        return row

    def on_add_clicked(self, _button):
        editor = InlineEditor()
        row = self.create_row(editor)
        self.listbox.add(row)
        self.listbox.show_all()

        def on_confirmed(editor, text):
            note = KanbanNote(text, hidden=editor.hidden, notch=self.notch)
            note.connect("changed", lambda _x: self._emit_changed())
            row.remove(editor)
            row.add(note)
            row.connect("destroy", self._on_row_destroy)
            self.listbox.show_all()
            self._emit_changed()

        def on_canceled(editor):
            row.destroy()

        def scroll_to_bottom():
            adj = self.scroller.get_vadjustment()
            adj.set_value(adj.get_upper())
            return False

        editor.connect("confirmed", on_confirmed)
        editor.connect("canceled", on_canceled)
        GLib.idle_add(scroll_to_bottom)

    def add_note(self, text, hidden=False, suppress_signal=False):
        note = KanbanNote(text, hidden=hidden, notch=self.notch)
        note.connect("changed", lambda _x: self._emit_changed())
        row = self.create_row(note)
        row.connect("destroy", self._on_row_destroy)
        self.listbox.add(row)
        self.listbox.show_all()
        if not suppress_signal:
            self._emit_changed()

    def get_notes(self) -> list[dict]:
        notes = []
        for row in self.listbox.get_children():
            children = row.get_children()
            if not children:
                continue
            child = children[0]
            if isinstance(child, KanbanNote):
                notes.append({"text": child.text, "hidden": child.hidden})
        return notes

    def clear_notes(self, suppress_signal=False):
        prev = self._suppress_changed
        self._suppress_changed = True
        try:
            for row in list(self.listbox.get_children()):
                row.destroy()
        finally:
            self._suppress_changed = prev
        if not suppress_signal:
            self._emit_changed()

    def _on_row_destroy(self, _row):
        self._emit_changed()

    def _emit_changed(self):
        if not self._suppress_changed:
            self.emit("changed")

    def on_drag_data_received(self, _widget, drag_context, _x, y, data, _info, time):
        text = data.get_text()
        if text:
            row = self.listbox.get_row_at_y(y)
            new_note = KanbanNote(text, notch=self.notch)
            new_note.connect("changed", lambda _x: self._emit_changed())
            new_row = self.create_row(new_note)
            new_row.connect("destroy", self._on_row_destroy)

            if row:
                self.listbox.insert(new_row, row.get_index())
            else:
                self.listbox.add(new_row)

            self.listbox.show_all()
            drag_context.finish(True, False, time)
            self._emit_changed()

    def on_drag_motion(self, _widget, drag_context, _x, _y, time):
        Gdk.drag_status(drag_context, Gdk.DragAction.MOVE, time)
        return True

    def on_drag_leave(self, widget, _drag_context, _time):
        parent = widget.get_parent()
        if parent is not None:
            gp = parent.get_parent()
            if gp is not None and hasattr(gp, "drag_unhighlight"):
                gp.drag_unhighlight()


# ---------------------------------------------------------------------------
# Board
# ---------------------------------------------------------------------------

class Kanban(Gtk.Box):
    def __init__(self, notch=None):
        super().__init__(name="kanban")
        self.notch = notch
        self.store = KanbanStore()
        self._loading = False
        self._save_timeout_id = None

        self.grid = Gtk.Grid(
            column_spacing=4,
            column_homogeneous=True,
            row_spacing=4,
        )
        self.grid.set_vexpand(True)
        self.add(self.grid)

        board = self.store.load_board()
        if not board:
            board = [{"title": t, "notes": []} for t in DEFAULT_COLUMNS]

        self.columns = [
            KanbanColumn(col["title"], notch=self.notch) for col in board
        ]

        vertical_mode = bool(
            data.PANEL_THEME == "Panel"
            and (
                data.BAR_POSITION in ["Left", "Right"]
                or data.PANEL_POSITION in ["Start", "End"]
            )
        )

        for i, column in enumerate(self.columns):
            if not vertical_mode:
                self.grid.attach(column, i, 0, 1, 1)
            else:
                self.grid.attach(column, 0, i, 1, 1)
            column.connect("changed", lambda _x: self.schedule_save())

        self._loading = True
        try:
            for column, col_data in zip(self.columns, board):
                column.clear_notes(suppress_signal=True)
                for note in col_data.get("notes") or []:
                    if isinstance(note, dict):
                        column.add_note(
                            note.get("text", ""),
                            hidden=bool(note.get("hidden")),
                            suppress_signal=True,
                        )
                    else:
                        column.add_note(str(note), suppress_signal=True)
        finally:
            self._loading = False

        self.show_all()

    def schedule_save(self):
        if self._loading:
            return
        # Debounce rapid DnD / multi-destroy sequences.
        if self._save_timeout_id is not None:
            GLib.source_remove(self._save_timeout_id)
        self._save_timeout_id = GLib.timeout_add(150, self._do_save)

    def _do_save(self):
        self._save_timeout_id = None
        self.save_state()
        return False

    def save_state(self):
        if self._loading:
            return
        board = [
            {"title": col.title, "notes": col.get_notes()} for col in self.columns
        ]
        try:
            self.store.save_board(board)
        except Exception as e:
            print(f"[kanban] Error saving state: {e}")

    def load_state(self):
        """Reload board from SQLite (rarely needed; kept for external callers)."""
        board = self.store.load_board()
        self._loading = True
        try:
            for column, col_data in zip(self.columns, board):
                column.title = col_data["title"]
                column.title_label.set_text(column.title)
                column.clear_notes(suppress_signal=True)
                for note in col_data.get("notes") or []:
                    if isinstance(note, dict):
                        column.add_note(
                            note.get("text", ""),
                            hidden=bool(note.get("hidden")),
                            suppress_signal=True,
                        )
                    else:
                        column.add_note(str(note), suppress_signal=True)
        finally:
            self._loading = False
