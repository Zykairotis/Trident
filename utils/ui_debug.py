import json
import subprocess
from datetime import datetime
from pathlib import Path

from fabric.hyprland.widgets import get_hyprland_connection
from gi.repository import Gdk, GLib, Gtk, Pango
from loguru import logger

import config.data as data
from widgets.wayland import GtkLayerShell, WaylandWindow


HIGHLIGHT_CLASS = "ui-debug-highlight"
LOG_PATH = Path(GLib.get_user_cache_dir()) / "trident" / "ui-debug.log"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
PICK_EVENT_MASKS = (
    Gdk.EventMask.POINTER_MOTION_MASK
    | Gdk.EventMask.ENTER_NOTIFY_MASK
    | Gdk.EventMask.LEAVE_NOTIFY_MASK
    | Gdk.EventMask.BUTTON_PRESS_MASK
    | Gdk.EventMask.BUTTON_RELEASE_MASK
)


class UiDebug:
    """One-shot widget picker for Trident's GTK surfaces."""

    def __init__(self, enabled=False):
        self.enabled = False
        self.picking = False
        self.last_selection = None

        self._start_enabled = bool(enabled)
        self._application = None
        self._roots = []
        self._bar_root = None
        self._hud = None
        self._hud_label = None
        self._hovered = None
        self._highlight_timeout = None
        self._consume_release = set()
        self._last_pointer = None
        self._last_event_debug = None
        self._hover_root = None
        self._pointer_poll_id = None
        self._hyprland = get_hyprland_connection()
        self._cursor_windows = []
        self._event_handler = self._dispatch_event

    def install(self, application, roots):
        self._application = application
        self._roots = [root for root in roots if isinstance(root, Gtk.Window)]
        self._bar_root = next(
            (root for root in self._roots if root.get_name() == "bar"), None
        )
        application.connect("shutdown", lambda *_: self.disable())
        if self._start_enabled:
            self.enable()
        return self

    def enable(self):
        if self.enabled:
            return True
        self.enabled = True
        self._ensure_hud()
        Gdk.event_handler_set(self._event_handler)
        logger.info("[UI-DEBUG] enabled; arm with Super+Ctrl+I or the Toolbox picker")
        return True

    def disable(self):
        if not self.enabled:
            return False
        self.disarm_dropper()
        self.enabled = False
        self._consume_release.clear()
        Gdk.event_handler_set(Gtk.main_do_event)
        logger.info("[UI-DEBUG] disabled")
        return True

    def toggle(self):
        return self.disable() if self.enabled else self.enable()

    def arm_dropper(self):
        if not self.enabled:
            self._notify("UI Debug is disabled", "Enable it in Settings → Miscellaneous")
            logger.warning("[UI-DEBUG] picker requested while debug mode is disabled")
            return False
        if self.picking:
            return True

        self._clear_highlight()
        self._install_pick_event_masks()
        self.picking = True
        self._enter_picker_submap()
        self._start_pointer_poll()
        self._set_crosshair(True)
        self._set_hud("Move over Trident UI · Enter/click selects · Esc cancels")
        self._show_hud()
        logger.info("[UI-DEBUG] dropper armed")
        return True

    def disarm_dropper(self, keep_highlight=False):
        was_picking = self.picking
        self.picking = False
        self._stop_pointer_poll()
        self._leave_picker_submap()
        self._set_crosshair(False)
        self._hide_hud()
        if not keep_highlight:
            self._clear_highlight()
        if was_picking:
            logger.info("[UI-DEBUG] dropper disarmed")
        return was_picking

    def cancel(self):
        if not self.picking:
            return False
        self.disarm_dropper()
        logger.info("[UI-DEBUG] pick cancelled")
        return True

    def select_pointer(self):
        """Select the current hover target without forwarding the mouse click."""
        if not self.picking:
            return False
        self._poll_pointer()
        target = self._hovered
        root = self._hover_root
        if target is None or root is None:
            self._set_hud("No Trident element under pointer · picker cancelled")
            self.cancel()
            return False
        self._select(target, root)
        return True

    def dump_last(self):
        if not self.last_selection:
            return "No UI debug selection yet"
        text = self._format_selection(self.last_selection)
        logger.info("\n{}", text)
        return text

    def copy_last(self):
        if not self.last_selection:
            return False
        self._copy_selection(self.last_selection)
        return True

    def _ensure_hud(self):
        if self._hud is not None:
            return

        self._hud_label = Gtk.Label(label="UI Debug")
        self._hud_label.set_name("ui-debug-hud-label")
        self._hud_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._hud_label.set_max_width_chars(80)

        content = Gtk.Box()
        content.set_name("ui-debug-hud-content")
        content.add(self._hud_label)

        self._hud = WaylandWindow(
            name="ui-debug-hud",
            title="trident-ui-debug",
            layer="overlay",
            anchor="top right",
            margin="58px 14px 0px 0px",
            exclusivity="none",
            keyboard_mode="none",
            child=content,
            visible=False,
        )
        self._hud.set_accept_focus(True)
        self._hud.set_can_focus(True)
        GtkLayerShell.set_exclusive_zone(self._hud, -1)
        self._hud.connect("key-press-event", self._on_hud_key_press)
        if self._application is not None:
            self._application.add_window(self._hud)

    def _bar_group_extent(self, widgets, side, bar_width):
        bounds = []

        def collect(widget):
            if not widget.get_visible() or not widget.get_mapped():
                return
            coordinates = widget.translate_coordinates(self._bar_root, 0, 0)
            if coordinates is not None:
                x, _y = coordinates
                bounds.append((x, x + widget.get_allocated_width()))
            if isinstance(widget, Gtk.Container):
                for child in widget.get_children():
                    collect(child)

        for widget in widgets:
            collect(widget)
        if not bounds:
            return 1
        if side == "left":
            return min(bar_width, max(end for _start, end in bounds) + 4)
        return min(bar_width, bar_width - min(start for start, _end in bounds) + 4)

    def _show_hud(self):
        self._ensure_hud()
        self._hud.set_keyboard_mode("none")
        self._hud.show_all()

    def _hide_hud(self):
        if self._hud is None:
            return
        self._hud.set_keyboard_mode("none")
        self._hud.hide()

    def _focus_hud(self):
        # Esc/right-click are captured by the Hyprland debug submap, so the HUD
        # does not need keyboard focus and cannot interfere with bar input.
        return False

    def _enter_picker_submap(self):
        try:
            self._hyprland.send_command("/dispatch submap ui-debug")
        except Exception:
            logger.exception("[UI-DEBUG] could not enter Hyprland picker submap")

    def _leave_picker_submap(self):
        try:
            self._hyprland.send_command("/dispatch submap reset")
        except Exception:
            logger.exception("[UI-DEBUG] could not reset Hyprland submap")

    def _start_pointer_poll(self):
        self._stop_pointer_poll()
        self._poll_pointer()
        self._pointer_poll_id = GLib.timeout_add(40, self._poll_pointer)

    def _stop_pointer_poll(self):
        if self._pointer_poll_id is not None:
            GLib.source_remove(self._pointer_poll_id)
            self._pointer_poll_id = None

    def _poll_pointer(self):
        if not self.picking:
            self._pointer_poll_id = None
            return False
        if self._bar_root is None or data.BAR_POSITION not in ("Top", "Bottom"):
            return True

        try:
            reply = self._hyprland.send_command("cursorpos").reply.decode().strip()
            screen_x, screen_y = (int(part.strip()) for part in reply.split(",", 1))
        except Exception:
            return True

        margins = self._bar_root.margin
        top_margin, _right_margin, _bottom_margin, left_margin = margins
        bar_x = screen_x - left_margin
        if data.BAR_POSITION == "Top":
            bar_y = screen_y - top_margin
        else:
            monitor = Gdk.Display.get_default().get_primary_monitor()
            monitor_height = monitor.get_geometry().height if monitor else 0
            bar_y = screen_y - (monitor_height - self._bar_root.get_allocated_height())

        bar_width = self._bar_root.get_allocated_width()
        bar_height = self._bar_root.get_allocated_height()
        left_extent = self._bar_group_extent(
            getattr(self._bar_root, "h_start_children", []), "left", bar_width
        )
        right_extent = self._bar_group_extent(
            getattr(self._bar_root, "h_end_children", []), "right", bar_width
        )
        over_bar_group = (
            0 <= bar_y < bar_height
            and 0 <= bar_x < bar_width
            and (bar_x < left_extent or bar_x >= bar_width - right_extent)
        )
        if over_bar_group:
            self._last_pointer = (bar_x, bar_y)
            target = self._deepest_widget_at(
                self._bar_root, self._bar_root, bar_x, bar_y
            )
            if target is not None:
                self._highlight(target, self._bar_root)
                self._set_hud(self._preview(target, self._bar_root))
            self._set_crosshair(True)
        elif self._hover_root is self._bar_root:
            self._clear_highlight()
        return True

    def _set_hud(self, text):
        if self._hud_label is not None:
            self._hud_label.set_text(text)

    def _on_hud_key_press(self, _widget, event):
        if event.keyval == Gdk.KEY_Escape:
            self._consume_release.clear()
            self.cancel()
            return True
        return False

    def _dispatch_event(self, event, *_args):
        try:
            if self.picking:
                event_widget = Gtk.get_event_widget(event)
                event_root = (
                    event_widget.get_toplevel() if event_widget is not None else None
                )
                self._last_event_debug = {
                    "type": str(event.type),
                    "widget": self._identity(event_widget),
                    "root": self._identity(event_root),
                    "registered_root": event_root in self._roots,
                }
            if self._consume_scheduled_release(event):
                return
            if self.picking and self._handle_pick_event(event):
                return
        except Exception:
            logger.exception("[UI-DEBUG] event handling failed")
        Gtk.main_do_event(event)
        if self.picking and event.type in (
            Gdk.EventType.MOTION_NOTIFY,
            Gdk.EventType.ENTER_NOTIFY,
            Gdk.EventType.LEAVE_NOTIFY,
        ):
            # Bar/buttons apply their normal pointer cursor while GTK dispatches
            # this event. Reapply the picker cursor afterwards on the concrete
            # child Gdk.Window, not only on the layer-shell root.
            self._set_event_crosshair(event)

    def _consume_scheduled_release(self, event):
        if event.type != Gdk.EventType.BUTTON_RELEASE:
            return False
        button = getattr(event, "button", 0)
        if button not in self._consume_release:
            return False
        self._consume_release.discard(button)
        return True

    def _handle_pick_event(self, event):
        event_type = event.type
        if (
            event_type == Gdk.EventType.KEY_PRESS
            and getattr(event, "keyval", 0) == Gdk.KEY_Escape
        ):
            self.cancel()
            return True

        event_widget = Gtk.get_event_widget(event)
        if event_widget is None:
            return False
        root = event_widget.get_toplevel()
        if root not in self._roots:
            return False

        if event_type in (
            Gdk.EventType.MOTION_NOTIFY,
            Gdk.EventType.ENTER_NOTIFY,
            Gdk.EventType.BUTTON_PRESS,
        ):
            target = self._target_under_pointer(root, event)
            if target is not None:
                self._highlight(target)
                self._set_hud(self._preview(target, root))

        if event_type != Gdk.EventType.BUTTON_PRESS:
            return False

        button = getattr(event, "button", 0)
        if button == 3:
            self._consume_release.add(button)
            self.cancel()
            return True
        if button != 1:
            return False

        target = self._target_under_pointer(root, event) or self._hovered
        self._consume_release.add(button)
        if target is not None:
            self._select(target, root)
        else:
            self.cancel()
        return True

    def _target_under_pointer(self, root, event):
        root_window = root.get_window()
        device = event.get_device()
        if root_window is None or device is None:
            return None
        _child_window, x, y, _mask = root_window.get_device_position(device)
        self._last_pointer = (x, y)
        return self._deepest_widget_at(root, root, x, y)

    def _deepest_widget_at(self, widget, root, x, y):
        if not widget.get_visible() or not widget.get_mapped():
            return None
        coordinates = widget.translate_coordinates(root, 0, 0)
        if coordinates is None:
            return None
        wx, wy = coordinates
        allocation = widget.get_allocation()
        if not (wx <= x < wx + allocation.width and wy <= y < wy + allocation.height):
            return None

        if isinstance(widget, Gtk.Container):
            for child in reversed(widget.get_children()):
                found = self._deepest_widget_at(child, root, x, y)
                if found is not None:
                    return found
        return widget

    def _highlight(self, widget, root=None):
        if widget is self._hovered:
            return
        self._clear_highlight()
        self._hovered = widget
        self._hover_root = root or widget.get_toplevel()
        widget.get_style_context().add_class(HIGHLIGHT_CLASS)
        widget.queue_draw()

    def _clear_highlight(self):
        if self._highlight_timeout is not None:
            GLib.source_remove(self._highlight_timeout)
            self._highlight_timeout = None
        if self._hovered is not None:
            self._hovered.get_style_context().remove_class(HIGHLIGHT_CLASS)
            self._hovered.queue_draw()
            self._hovered = None
            self._hover_root = None

    def _select(self, widget, root):
        selection = self.describe(widget, root)
        self.last_selection = selection
        message = self._format_selection(selection)

        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as log_file:
            log_file.write(f"\n{datetime.now().isoformat(timespec='seconds')}\n{message}\n")

        logger.info("\n{}", message)
        self._copy_selection(selection)
        self._notify("Trident UI selected", selection["selector"])

        # The picker consumes the selection click before GTK sees it. Restore
        # focus explicitly so editable widgets (notably Kanban's TextView)
        # accept typing immediately after inspection.
        try:
            if widget.get_can_focus():
                widget.grab_focus()
        except (AttributeError, RuntimeError):
            pass

        self.disarm_dropper(keep_highlight=True)
        self._highlight_timeout = GLib.timeout_add(
            1000, self._finish_selection_highlight
        )

    def _finish_selection_highlight(self):
        self._highlight_timeout = None
        if self._hovered is not None:
            self._hovered.get_style_context().remove_class(HIGHLIGHT_CLASS)
            self._hovered.queue_draw()
            self._hovered = None
            self._hover_root = None
        return False

    def describe(self, widget, root=None):
        root = root or widget.get_toplevel()
        allocation = widget.get_allocation()
        parent = widget.get_parent()
        parent_allocation = parent.get_allocation() if parent is not None else None
        root_allocation = root.get_allocation()
        name = self._widget_name(widget)
        selector = f"#{name}" if name else widget.__class__.__name__
        path = self._widget_path(widget)
        style_classes = list(widget.get_style_context().list_classes() or [])
        min_width, natural_width = widget.get_preferred_width()
        min_height, natural_height = widget.get_preferred_height()
        requested_width, requested_height = widget.get_size_request()
        source_references = self._find_source_references(name)

        return {
            "pick_id": datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3],
            "name": name or "(unnamed)",
            "selector": selector,
            "type": widget.__class__.__name__,
            "python_type": (
                f"{widget.__class__.__module__}.{widget.__class__.__name__}"
            ),
            "owner": self._owner(widget),
            "path": path,
            "indexed_path": self._indexed_widget_path(widget),
            "size": f"{allocation.width}×{allocation.height}",
            "position": f"{allocation.x},{allocation.y}",
            "pointer": (
                f"{self._last_pointer[0]},{self._last_pointer[1]}"
                if self._last_pointer is not None
                else "unknown"
            ),
            "size_request": f"{requested_width}×{requested_height}",
            "preferred": (
                f"width {min_width}..{natural_width}, "
                f"height {min_height}..{natural_height}"
            ),
            "parent": (
                f"{self._identity(parent)} · "
                f"{parent_allocation.width}×{parent_allocation.height}"
                if parent is not None
                else "none"
            ),
            "root": (
                f"{self._identity(root)} · "
                f"{root_allocation.width}×{root_allocation.height}"
            ),
            "layout": {
                "halign": widget.get_halign().value_nick,
                "valign": widget.get_valign().value_nick,
                "hexpand": bool(widget.get_hexpand()),
                "vexpand": bool(widget.get_vexpand()),
                "margins": [
                    widget.get_margin_top(),
                    widget.get_margin_end(),
                    widget.get_margin_bottom(),
                    widget.get_margin_start(),
                ],
            },
            "visible": bool(widget.get_visible()),
            "mapped": bool(widget.get_mapped()),
            "sensitive": bool(widget.get_sensitive()),
            "opacity": round(widget.get_opacity(), 3),
            "state_flags": str(widget.get_state_flags()),
            "style_classes": style_classes,
            "content": self._widget_content(widget),
            "source_hints": self._source_hints(root, path),
            "source_references": source_references,
        }

    def _preview(self, widget, root):
        info = self.describe(widget, root)
        return f'{info["selector"]} · {info["type"]} · {info["size"]}'

    def _widget_path(self, widget):
        parts = []
        current = widget
        while current is not None:
            name = self._widget_name(current)
            parts.append(f"#{name}" if name else current.__class__.__name__)
            current = current.get_parent()
        return " > ".join(reversed(parts))

    def _indexed_widget_path(self, widget):
        parts = []
        current = widget
        while current is not None:
            parent = current.get_parent()
            identity = self._identity(current)
            if isinstance(parent, Gtk.Container):
                children = parent.get_children()
                try:
                    identity = f"{identity}[{children.index(current)}]"
                except ValueError:
                    pass
            parts.append(identity)
            current = parent
        return " > ".join(reversed(parts))

    def _identity(self, widget):
        if widget is None:
            return "none"
        name = self._widget_name(widget)
        return f"#{name}:{widget.__class__.__name__}" if name else widget.__class__.__name__

    @staticmethod
    def _owner(widget):
        current = widget
        fallback = "unknown"
        while current is not None:
            module = current.__class__.__module__
            qualified = f"{module}.{current.__class__.__name__}"
            if module.startswith("modules."):
                return qualified
            if module.startswith("widgets."):
                fallback = qualified
            current = current.get_parent()
        return fallback

    @staticmethod
    def _widget_content(widget):
        value = ""
        if isinstance(widget, Gtk.Label):
            value = widget.get_text()
        elif isinstance(widget, Gtk.Button):
            value = widget.get_label() or ""
        elif isinstance(widget, Gtk.Image):
            storage = widget.get_storage_type()
            if storage == Gtk.ImageType.ICON_NAME:
                icon_name, _icon_size = widget.get_icon_name()
                value = f"icon-name={icon_name}"
            elif storage == Gtk.ImageType.PIXBUF:
                pixbuf = widget.get_pixbuf()
                if pixbuf is not None:
                    value = f"pixbuf={pixbuf.get_width()}×{pixbuf.get_height()}"
            else:
                value = f"image-storage={storage.value_nick}"
        value = " ".join(value.split())
        return value[:160]

    @staticmethod
    def _find_source_references(name):
        if not name or name == "(unnamed)":
            return []
        needles = (
            f'name="{name}"',
            f"name='{name}'",
            f'set_name("{name}")',
            f"set_name('{name}')",
            f"#{name}",
        )
        search_roots = (
            PROJECT_ROOT / "modules",
            PROJECT_ROOT / "widgets",
            PROJECT_ROOT / "styles",
            PROJECT_ROOT / "config",
        )
        references = []
        for search_root in search_roots:
            if not search_root.exists():
                continue
            for path in search_root.rglob("*"):
                if path.suffix not in {".py", ".css"}:
                    continue
                try:
                    lines = path.read_text(encoding="utf-8").splitlines()
                except (OSError, UnicodeDecodeError):
                    continue
                for line_number, line in enumerate(lines, 1):
                    if any(needle in line for needle in needles):
                        relative = path.relative_to(PROJECT_ROOT)
                        references.append(f"{relative}:{line_number}")
                        if len(references) >= 12:
                            return references
        return references

    @staticmethod
    def _widget_name(widget):
        name = widget.get_name() or ""
        type_name = widget.__class__.__name__
        gtype_name = getattr(getattr(widget, "__gtype__", None), "name", "")
        default_names = {
            type_name,
            f"Gtk{type_name}",
            type_name.lower(),
            f"gtk{type_name.lower()}",
            gtype_name,
        }
        return "" if name in default_names else name

    @staticmethod
    def _source_hints(root, path):
        root_name = root.get_name() or ""
        hints = {
            "bar": ["modules/bar.py", "styles/bar.css"],
            "notch": ["modules/notch.py", "styles/notch.css"],
            "dock": ["modules/dock.py", "styles/dock.css"],
            "notification": [
                "modules/notifications.py",
                "styles/notifications.css",
            ],
            "corners": ["modules/corners.py"],
            "desktop-widgets": ["modules/deskwidgets.py", "styles/widgets.css"],
        }.get(root_name, [])
        if "toolbox" in path:
            hints = ["modules/tools.py", "styles/tools.css"]
        return hints

    @staticmethod
    def _format_selection(selection):
        return "\n".join(
            [
                "[UI-DEBUG] selected via dropper",
                f'  name:         {selection["name"]}',
                f'  selector:     {selection["selector"]}',
                f'  type:         {selection["type"]}',
                f'  python type:  {selection["python_type"]}',
                f'  owner:        {selection["owner"]}',
                f'  path:         {selection["path"]}',
                f'  indexed path: {selection["indexed_path"]}',
                f'  allocation:   {selection["size"]} at {selection["position"]}',
                f'  pointer:      {selection["pointer"]}',
                f'  request:      {selection["size_request"]}',
                f'  preferred:    {selection["preferred"]}',
                f'  parent:       {selection["parent"]}',
                f'  root:         {selection["root"]}',
                f'  layout:       {json.dumps(selection["layout"])}',
                f'  visible:      {selection["visible"]} (mapped: {selection["mapped"]})',
                f'  interactive:  sensitive={selection["sensitive"]} opacity={selection["opacity"]}',
                f'  state:        {selection["state_flags"]}',
                f'  style-class:  {json.dumps(selection["style_classes"])}',
                f'  content:      {selection["content"] or "(none)"}',
                f'  source hints: {", ".join(selection["source_hints"]) or "unknown"}',
                f'  exact refs:   {", ".join(selection["source_references"]) or "none"}',
                f'  pick id:      {selection["pick_id"]}',
            ]
        )

    @staticmethod
    def _copy_selection(selection):
        clipboard_text = UiDebug._format_selection(selection)
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(clipboard_text, -1)
        clipboard.store()

    @staticmethod
    def _notify(title, body):
        try:
            subprocess.Popen(
                ["notify-send", title, body],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass

    def _set_crosshair(self, enabled):
        display = Gdk.Display.get_default()
        cursor = (
            Gdk.Cursor.new_from_name(display, "crosshair")
            if enabled and display
            else None
        )
        windows = list(self._cursor_windows)
        windows.extend(root.get_window() for root in self._roots)
        for window in windows:
            if window is None:
                continue
            try:
                window.set_cursor(cursor)
            except RuntimeError:
                pass
        if not enabled:
            self._cursor_windows.clear()

    def _install_pick_event_masks(self):
        """Request pointer events from compact/windowless bar widgets.

        Expanded panels already request motion events for scrolling and hover
        effects. The compact bar mostly relies on click/enter handlers, so its
        shared Gdk windows otherwise never send continuous motion to the global
        picker.
        """

        def install(widget):
            try:
                widget.add_events(PICK_EVENT_MASKS)
                window = widget.get_window()
                if window is not None:
                    window.set_events(window.get_events() | PICK_EVENT_MASKS)
            except (RuntimeError, TypeError):
                pass
            if isinstance(widget, Gtk.Container):
                for child in widget.get_children():
                    install(child)

        for root in self._roots:
            install(root)

    def _set_event_crosshair(self, event):
        display = Gdk.Display.get_default()
        if display is None:
            return
        cursor = Gdk.Cursor.new_from_name(display, "crosshair")
        event_window = event.get_window()
        event_widget = Gtk.get_event_widget(event)
        widget_window = event_widget.get_window() if event_widget is not None else None
        for window in (event_window, widget_window):
            if window is None:
                continue
            try:
                window.set_cursor(cursor)
            except RuntimeError:
                continue
            if not any(window is known for known in self._cursor_windows):
                self._cursor_windows.append(window)
