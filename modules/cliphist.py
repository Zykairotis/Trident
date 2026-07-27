import os
import re
import subprocess
import sys
import tempfile
import time
from threading import Thread

from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.entry import Entry
from fabric.widgets.image import Image
from fabric.widgets.label import Label
from fabric.widgets.scrolledwindow import ScrolledWindow
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

import modules.icons as icons

DISPLAY_LIMIT = 50
BATCH_SIZE = 10
# Extra settle time after focus restore before injecting paste keys.
# Terminals need longer: Wayland clipboard ownership + shell focus lag.
PASTE_INJECT_DELAY_MS = 80
TERMINAL_PASTE_INJECT_DELAY_MS = 280
CLIPBOARD_SETTLE_ATTEMPTS = 12
CLIPBOARD_SETTLE_INTERVAL_S = 0.04
TERMINAL_CLASSES = {
    "alacritty",
    "com.mitchellh.ghostty",
    "foot",
    "ghostty",
    "kitty",
    "org.wezfurlong.wezterm",
    "org.wezfurlong.wezterm-gui",
    "rio",
    "terminator",
    "wezterm",
    "wezterm-gui",
    "wezterm-scratchpad",
    "xterm",
}
# Match scratchpads / renamed clients (e.g. wezterm-scratchpad).
TERMINAL_CLASS_FRAGMENTS = (
    "alacritty",
    "ghostty",
    "kitty",
    "wezterm",
    "foot",
    "xterm",
    "terminator",
    "rio",
)


def _is_terminal_class(class_name: str) -> bool:
    name = (class_name or "").casefold()
    if not name:
        return False
    if name in TERMINAL_CLASSES:
        return True
    return any(fragment in name for fragment in TERMINAL_CLASS_FRAGMENTS)


class ClipHistory(Box):
    def __init__(self, **kwargs):
        super().__init__(
            name="clip-history",
            visible=False,
            all_visible=False,
            **kwargs,
        )
        self.add_style_class("glass-clipboard")

        self.tmp_dir = tempfile.mkdtemp(prefix="cliphist-")
        self.image_cache = {}
        
        self.notch = kwargs["notch"]
        self.selected_index = -1
        self._hovered_item_id = None
        self._last_paste_debug = None
        self._arranger_handler = 0
        self.clipboard_items = []
        self._displayed_items = []
        self._loading = False
        self._pending_updates = False
        self._is_open = False
        self._session_generation = 0
        self._render_generation = 0
        self._render_complete = False

        self.viewport = Box(name="viewport", spacing=4, orientation="v")
        self.search_entry = Entry(
            name="search-entry",
            placeholder="Search Clipboard History...",
            h_expand=True,
            h_align="fill",
            notify_text=self.filter_items,
            on_key_press_event=self.on_search_entry_key_press,
        )
        self.search_entry.props.xalign = 0.5
        
        self.scrolled_window = ScrolledWindow(
            name="scrolled-window",
            spacing=10,
            h_expand=True,
            v_expand=True,
            h_align="fill",
            v_align="fill",
            child=self.viewport,
            propagate_width=False,
            propagate_height=False,
        )

        self.header_box = Box(
            name="header_box",
            spacing=10,
            orientation="h",
            children=[
                Button(
                    name="clear-button",
                    child=Label(name="clear-label", markup=icons.trash),
                    on_clicked=lambda *_: self.clear_history(),
                ),
                self.search_entry,
                Button(
                    name="close-button",
                    child=Label(name="close-label", markup=icons.cancel),
                    tooltip_text="Exit",
                    on_clicked=lambda *_: self.close()
                ),
            ],
        )

        self.history_box = Box(
            name="launcher-box",
            spacing=10,
            h_expand=True,
            orientation="v",
            children=[
                self.header_box,
                self.scrolled_window,
            ],
        )

        self.add(self.history_box)
        self.show_all()

    def close(self):
        """Close the clipboard history panel"""
        self.notch.close_notch()

    def cancel_pending(self):
        """Invalidate all hidden-panel work without touching cliphist storage."""
        self._is_open = False
        self._session_generation += 1
        self._render_generation += 1
        self._loading = False
        self._pending_updates = False
        self.selected_index = -1
        self._hovered_item_id = None
        self._cancel_arranger()
        return False

    def _cancel_arranger(self):
        if not self._arranger_handler:
            return
        try:
            GLib.source_remove(self._arranger_handler)
        except GLib.Error:
            pass
        self._arranger_handler = 0

    def open(self):
        """Open the clipboard history panel and load items"""
        self.cancel_pending()
        self._is_open = True
        self._loading = True
        self.search_entry.set_text("")
        self.search_entry.grab_focus()
        session_generation = self._session_generation

        Thread(
            target=self._load_clipboard_items,
            args=(session_generation,),
            daemon=True,
        ).start()

    def _load_clipboard_items(self, session_generation):
        try:
            result = subprocess.run(
                ["cliphist", "list"],
                capture_output=True,
                check=True,
            )
            # `cliphist list` is newest-first. Keep the full database intact,
            # but expose only the newest entries to Trident's widget tree.
            items = [
                line
                for line in result.stdout.decode("utf-8", errors="replace").splitlines()
                if "<meta http-equiv" not in line
            ][:DISPLAY_LIMIT]
            GLib.idle_add(
                self._finish_loading_clipboard_items, items, session_generation
            )
        except subprocess.CalledProcessError as error:
            print(f"Error loading clipboard history: {error}", file=sys.stderr)
            GLib.idle_add(
                self._finish_loading_clipboard_items, None, session_generation
            )
        except Exception as error:
            print(f"Unexpected error: {error}", file=sys.stderr)
            GLib.idle_add(
                self._finish_loading_clipboard_items, None, session_generation
            )

    def _finish_loading_clipboard_items(self, items, session_generation):
        if (
            not self._is_open
            or session_generation != self._session_generation
        ):
            return False
        if items is not None:
            self._update_items(items)
        self._loading = False
        if self._pending_updates:
            self._pending_updates = False
            self.open()
        return False

    def _update_items(self, new_items):
        """Update the items list from main thread"""
        if (
            new_items == self.clipboard_items
            and self._render_complete
            and self.viewport.get_children()
        ):
            self._displayed_items = list(new_items)
            self.selected_index = -1
            return
        self.clipboard_items = new_items
        self.display_clipboard_items()

    def display_clipboard_items(self, filter_text=""):
        """Display clipboard items in the viewport"""
        if not self._is_open:
            return
        self._cancel_arranger()
        self._render_generation += 1
        render_generation = self._render_generation
        session_generation = self._session_generation
        self._render_complete = False
        self.viewport.children = []
        self.selected_index = -1
        

        filtered_items = []
        for item in self.clipboard_items:

            content = item.split('\t', 1)[1] if '\t' in item else item
            if filter_text.lower() in content.lower():
                filtered_items.append(item)
        self._displayed_items = filtered_items
        

        if not filtered_items:

            container = Box(
                name="no-clip-container",
                orientation="v",
                h_align="center",
                v_align="center",
                h_expand=True,
                v_expand=True
            )
            

            label = Label(
                name="no-clip",
                markup=icons.clipboard,
                h_align="center",
                v_align="center",
            )
            
            container.add(label)
            self.viewport.add(container)
            self._render_complete = True
            return
            

        self._display_items_batch(
            filtered_items,
            0,
            BATCH_SIZE,
            session_generation,
            render_generation,
        )

    def _display_items_batch(
        self,
        items,
        start,
        batch_size,
        session_generation,
        render_generation,
    ):
        """Display items in batches to keep UI responsive"""
        self._arranger_handler = 0
        if (
            not self._is_open
            or session_generation != self._session_generation
            or render_generation != self._render_generation
        ):
            return False
        end = min(start + batch_size, len(items))
        
        for i in range(start, end):
            item = items[i]
            self.viewport.add(
                self.create_clipboard_item(
                    item, session_generation, render_generation
                )
            )
        

        if end < len(items):
            self._arranger_handler = GLib.idle_add(
                self._display_items_batch,
                items,
                end,
                batch_size,
                session_generation,
                render_generation,
            )
        else:
            self._render_complete = True

            if self.search_entry.get_text() and self.viewport.get_children():
                self.update_selection(0)
        return False

    def create_clipboard_item(
        self, item, session_generation, render_generation
    ):
        """Create a button for a clipboard item"""

        parts = item.split('\t', 1)
        item_id = parts[0] if len(parts) > 1 else "0"
        content = parts[1] if len(parts) > 1 else item
        

        display_text = content.strip()
        if len(display_text) > 100:
            display_text = display_text[:97] + "..."
        

        is_image = self.is_image_data(content)
        
        if is_image:

            button = Button(
                name="slot-button",
                child=Box(
                    name="slot-box",
                    orientation="h",
                    spacing=10,
                    children=[
                        Image(name="clip-icon", h_align="start"),
                        Label(
                            name="clip-label",
                            label="[Image]",
                            ellipsization="end",
                            v_align="center",
                            h_align="start",
                            h_expand=True,
                        ),
                    ],
                ),
                tooltip_text="Image · Shift+click / Shift+Enter: paste",
                on_clicked=lambda *_, id=item_id: self.paste_item(id),
            )

            self._load_image_preview_async(
                item_id, button, session_generation, render_generation
            )
        else:

            button = self.create_text_item_button(item_id, display_text)
        

        button.connect("key-press-event", lambda widget, event, id=item_id: self.on_item_key_press(widget, event, id))
        button.connect(
            "button-press-event",
            lambda widget, event, id=item_id: self.on_item_button_press(
                widget, event, id
            ),
        )
        button.connect(
            "enter-notify-event",
            lambda widget, event, id=item_id: self.on_item_pointer_enter(
                widget, event, id
            ),
        )
        button.connect("leave-notify-event", self.on_item_pointer_leave)
        

        button.set_can_focus(True)
        button.add_events(
            Gdk.EventMask.KEY_PRESS_MASK
            | Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
            
        return button

    def _load_image_preview_async(
        self, item_id, button, session_generation, render_generation
    ):
        def load_image():
            try:
                result = subprocess.run(
                    ["cliphist", "decode", item_id],
                    capture_output=True,
                    check=True,
                )
                GLib.idle_add(
                    self._set_image_preview,
                    item_id,
                    button,
                    result.stdout,
                    session_generation,
                    render_generation,
                )
            except subprocess.CalledProcessError as error:
                print(f"Error loading image preview: {error}", file=sys.stderr)

        if (
            item_id in self.image_cache
            and self._is_open
            and session_generation == self._session_generation
            and render_generation == self._render_generation
        ):
            self._update_image_button(button, self.image_cache[item_id])
        else:
            Thread(target=load_image, daemon=True).start()

    def _set_image_preview(
        self,
        item_id,
        button,
        image_data,
        session_generation,
        render_generation,
    ):
        if (
            not self._is_open
            or session_generation != self._session_generation
            or render_generation != self._render_generation
            or button.get_parent() is None
        ):
            return False
        try:
            loader = GdkPixbuf.PixbufLoader()
            loader.write(image_data)
            loader.close()
            pixbuf = loader.get_pixbuf()
            width, height = pixbuf.get_width(), pixbuf.get_height()
            max_size = 72
            if width > height:
                new_width, new_height = max_size, int(height * max_size / width)
            else:
                new_width, new_height = int(width * max_size / height), max_size
            pixbuf = pixbuf.scale_simple(new_width, new_height, GdkPixbuf.InterpType.BILINEAR)
            self.image_cache[item_id] = pixbuf
            self._update_image_button(button, pixbuf)
        except Exception as error:
            print(f"Error loading image preview: {error}", file=sys.stderr)
        return False

    def _update_image_button(self, button, pixbuf):
        """Update the button with the loaded image preview"""
        box = button.get_child()
        if box and len(box.get_children()) > 0:
            image_widget = box.get_children()[0]
            if isinstance(image_widget, Image):
                image_widget.set_from_pixbuf(pixbuf)

    def create_text_item_button(self, item_id, display_text):
        """Create a button for a text clipboard item"""
        return Button(
            name="slot-button",
            child=Box(
                name="slot-box",
                orientation="h",
                spacing=10,
                children=[
                    Label(
                        name="clip-icon",
                        markup=icons.clip_text,
                        h_align="start",
                    ),
                    Label(
                        name="clip-label",
                        label=display_text,
                        ellipsization="end",
                        v_align="center",
                        h_align="start",
                        h_expand=True,
                    ),
                ],
            ),
            tooltip_text=f"{display_text}\nShift+click / Shift+Enter: paste",
            on_clicked=lambda *_: self.paste_item(item_id),
        )

    def is_image_data(self, content):
        """Determine if clipboard content is likely an image"""

        return (
            content.startswith("data:image/") or
            content.startswith("\x89PNG") or
            content.startswith("GIF8") or
            content.startswith("\xff\xd8\xff") or
            re.match(r'^\s*<img\s+', content) is not None or
            "binary" in content.lower() and any(ext in content.lower() for ext in ["jpg", "jpeg", "png", "bmp", "gif"])
        )

    @staticmethod
    def _clipboard_matches(expected: bytes, actual: bytes) -> bool:
        """Compare clipboard bytes, tolerating trailing newline differences."""
        if actual == expected:
            return True
        return actual.rstrip(b"\n\r") == expected.rstrip(b"\n\r")

    def _copy_decoded_to_clipboard(self, payload: bytes) -> None:
        """Publish payload via wl-copy and wait until the selection has settled.

        Terminals paste immediately on Ctrl+Shift+V. If we inject keys before
        the compositor finishes taking ownership of the new selection, the
        previous clipboard contents get pasted instead.
        """
        subprocess.run(["wl-copy"], input=payload, check=True)
        # Small images/binary can be large; only settle-check a prefix sample
        # when the payload is huge so we do not stall the UI thread pool.
        sample = payload if len(payload) <= 256 * 1024 else payload[:4096]
        for _ in range(CLIPBOARD_SETTLE_ATTEMPTS):
            try:
                pasted = subprocess.run(
                    ["wl-paste", "--no-newline"],
                    capture_output=True,
                    timeout=1,
                    check=False,
                )
            except (FileNotFoundError, subprocess.TimeoutExpired):
                break
            actual = pasted.stdout or b""
            if len(payload) <= 256 * 1024:
                if self._clipboard_matches(payload, actual):
                    return
            else:
                if actual.startswith(sample) or sample.startswith(actual[: len(sample)]):
                    return
            time.sleep(CLIPBOARD_SETTLE_INTERVAL_S)

    def paste_item(self, item_id, paste_into_window: bool = False):
        """Copy selected item to clipboard; optionally Ctrl+V into last active window."""
        session_generation = self._session_generation

        def paste():
            try:
                result = subprocess.run(
                    ["cliphist", "decode", item_id],
                    capture_output=True,
                    check=True,
                )
                self._copy_decoded_to_clipboard(result.stdout)
                GLib.idle_add(
                    self._finish_clipboard_action,
                    paste_into_window,
                    session_generation,
                )
            except subprocess.CalledProcessError as e:
                print(f"Error pasting clipboard item: {e}", file=sys.stderr)
        Thread(target=paste, daemon=True).start()

    def _finish_clipboard_action(self, paste_into_window, session_generation):
        if session_generation != self._session_generation or not self._is_open:
            return False
        self.notch.close_notch(
            after_focus=self._send_paste_shortcut if paste_into_window else None
        )
        return False

    def _send_paste_shortcut(self, target):
        if target is None:
            return
        terminal_target = _is_terminal_class(target.class_name)
        modifiers = "CTRL SHIFT" if terminal_target else "CTRL"
        inject_delay_ms = (
            TERMINAL_PASTE_INJECT_DELAY_MS
            if terminal_target
            else PASTE_INJECT_DELAY_MS
        )
        self._last_paste_debug = {
            "state": "scheduled",
            "terminal": terminal_target,
            "class": target.class_name,
            "delay_ms": inject_delay_ms,
        }

        # wtype -s is a short secondary pause right before the key event.
        wtype_pre_type_ms = 40
        if terminal_target:
            # Terminals: Ctrl+Shift+V. Do NOT use hyprland sendshortcut here —
            # it often returns "ok" without the emulator actually pasting, which
            # short-circuited the real wtype/ydotool path and made Shift+Enter
            # appear completely broken.
            wtype_command = [
                "wtype",
                "-s",
                str(wtype_pre_type_ms),
                "-M",
                "ctrl",
                "-M",
                "shift",
                "-k",
                "v",
                "-m",
                "shift",
                "-m",
                "ctrl",
            ]
            ydotool_command = [
                "ydotool",
                "key",
                "--",
                "29:1",
                "42:1",
                "47:1",
                "47:0",
                "42:0",
                "29:0",
            ]
        else:
            wtype_command = [
                "wtype",
                "-s",
                str(wtype_pre_type_ms),
                "-M",
                "ctrl",
                "-k",
                "v",
                "-m",
                "ctrl",
            ]
            ydotool_command = [
                "ydotool",
                "key",
                "--",
                "29:1",
                "47:1",
                "47:0",
                "29:0",
            ]

        def _try_sendshortcut() -> bool:
            # GUI apps only. Must run on the GTK main thread.
            if terminal_target or target.xwayland:
                return False
            try:
                # Prefer key name "v" — keycode form is flaky across Hyprland builds.
                reply = self.notch._hyprland_connection.send_command(
                    f"/dispatch sendshortcut {modifiers},v,address:{target.address}"
                )
                response = reply.reply.decode(errors="replace").strip()
                self._last_paste_debug["sendshortcut_response"] = response
                if response == "ok":
                    self._last_paste_debug["state"] = "sendshortcut-finished"
                    return True
            except Exception as error:
                self._last_paste_debug["sendshortcut_error"] = str(error)
            return False

        def _do_key_injection():
            # Re-assert focus right before injecting keys. Layer-shell close can
            # leave focus on an unexpected surface even after the earlier restore.
            try:
                subprocess.run(
                    [
                        "hyprctl",
                        "dispatch",
                        "focuswindow",
                        f"address:{target.address}",
                    ],
                    capture_output=True,
                    timeout=1,
                    check=False,
                )
                time.sleep(0.05)
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass

            ydotool_environment = os.environ.copy()
            user_socket = f"/run/user/{os.getuid()}/.ydotool_socket"
            if os.path.exists(user_socket):
                ydotool_environment["YDOTOOL_SOCKET"] = user_socket

            # Prefer wtype (Wayland-native) over ydotool.
            try:
                result = subprocess.run(
                    wtype_command,
                    capture_output=True,
                    timeout=3,
                )
                self._last_paste_debug.update(
                    state="wtype-finished",
                    returncode=result.returncode,
                    stderr=result.stderr.decode(errors="replace").strip(),
                )
                if result.returncode == 0:
                    return
            except (FileNotFoundError, subprocess.TimeoutExpired) as error:
                result = None
                self._last_paste_debug["wtype_error"] = str(error)

            if terminal_target:
                time.sleep(0.05)
            try:
                result = subprocess.run(
                    ydotool_command,
                    capture_output=True,
                    timeout=3,
                    env=ydotool_environment,
                )
                self._last_paste_debug.update(
                    state="ydotool-finished",
                    socket=ydotool_environment.get("YDOTOOL_SOCKET"),
                    returncode=result.returncode,
                    stderr=result.stderr.decode(errors="replace").strip(),
                )
                if result.returncode != 0:
                    print(
                        f"[cliphist] paste fallback failed: "
                        f"{result.stderr.decode(errors='replace').strip()}",
                        file=sys.stderr,
                    )
            except Exception as error:
                print(
                    f"[cliphist] paste fallback failed: {error}",
                    file=sys.stderr,
                )

        def _on_inject_delay():
            # Wait so focus restore + wl-copy ownership finish before paste.
            if _try_sendshortcut():
                return False
            Thread(target=_do_key_injection, daemon=True).start()
            return False

        GLib.timeout_add(inject_delay_ms, _on_inject_delay)

    def delete_item(self, item_id):
        """Delete the selected clipboard item without blocking GTK."""
        def delete():
            try:
                subprocess.run(
                    ["cliphist", "delete", item_id],
                    check=True
                )
                GLib.idle_add(self._refresh_after_mutation)
            except subprocess.CalledProcessError as e:
                print(f"Error deleting clipboard item: {e}", file=sys.stderr)
        Thread(target=delete, daemon=True).start()

    def clear_history(self):
        """Clear all clipboard history without blocking GTK."""
        def clear():
            try:
                subprocess.run(["cliphist", "wipe"], check=True)
                GLib.idle_add(self._refresh_after_mutation)
            except subprocess.CalledProcessError as e:
                print(f"Error clearing clipboard history: {e}", file=sys.stderr)
        Thread(target=clear, daemon=True).start()

    def _refresh_after_mutation(self):
        self._pending_updates = True
        if not self._loading and self._is_open:
            self.open()
        return False

    def filter_items(self, entry, *_):
        """Filter clipboard items based on search text"""
        if self._is_open:
            self.display_clipboard_items(entry.get_text())

    def on_search_entry_key_press(self, widget, event):
        """Handle key presses in the search entry"""
        if event.keyval == Gdk.KEY_Down:
            self.move_selection(1)
            return True
        elif event.keyval == Gdk.KEY_Up:
            self.move_selection(-1)
            return True
        elif event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            paste_into_window = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
            # Prefer keyboard selection. Hover used to win on Shift+Enter and
            # could paste a different row than the highlighted one.
            if self.selected_index != -1:
                self.use_selected_item(paste_into_window=paste_into_window)
            else:
                hovered_item_id = self._get_hovered_item_id()
                if hovered_item_id is not None:
                    self.paste_item(
                        hovered_item_id, paste_into_window=paste_into_window
                    )
            return True
        elif event.keyval == Gdk.KEY_Delete:
            self.delete_selected_item()
            return True
        elif event.keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def _get_hovered_item_id(self):
        """Resolve the history row currently under the pointer.

        GtkButton does not consistently emit enter-notify-event when its child
        widgets own the pointer crossing. Prefer PRELIGHT when available, then
        compare the Wayland-surface pointer coordinates with each row directly.
        """
        buttons = self.viewport.get_children()
        for index, button in enumerate(buttons):
            if button.get_state_flags() & Gtk.StateFlags.PRELIGHT:
                return self._select_pointer_item(index)

        try:
            pointer = self.get_display().get_default_seat().get_pointer()
            _screen, pointer_x, pointer_y = pointer.get_position()
            for index, button in enumerate(buttons):
                coordinates = button.translate_coordinates(self.notch, 0, 0)
                row_x, row_y = coordinates[-2:]
                if (
                    row_x <= pointer_x < row_x + button.get_allocated_width()
                    and row_y <= pointer_y < row_y + button.get_allocated_height()
                ):
                    return self._select_pointer_item(index)
        except (AttributeError, TypeError, ValueError):
            pass
        return self._hovered_item_id

    def _select_pointer_item(self, index):
        if index >= len(self._displayed_items):
            return None
        item_id = self._displayed_items[index].split("\t", 1)[0]
        self._hovered_item_id = item_id
        self.update_selection(index)
        return item_id

    def update_selection(self, new_index):
        """Update the selected item in the viewport"""
        children = self.viewport.get_children()
        

        if self.selected_index != -1 and self.selected_index < len(children):
            current_button = children[self.selected_index]
            current_button.get_style_context().remove_class("selected")
            

        if new_index != -1 and new_index < len(children):
            new_button = children[new_index]
            new_button.get_style_context().add_class("selected")
            self.selected_index = new_index
            self.scroll_to_selected(new_button)
        else:
            self.selected_index = -1

    def move_selection(self, delta):
        """Move the selection up or down"""
        children = self.viewport.get_children()
        if not children:
            return
            

        if self.selected_index == -1 and delta == 1:
            new_index = 0
        else:
            new_index = self.selected_index + delta
            
        new_index = max(0, min(new_index, len(children) - 1))
        self.update_selection(new_index)

    def scroll_to_selected(self, button):
        """Scroll to ensure the selected item is visible"""
        session_generation = self._session_generation

        def scroll():
            if (
                not self._is_open
                or session_generation != self._session_generation
            ):
                return False
            adj = self.scrolled_window.get_vadjustment()
            alloc = button.get_allocation()
            if alloc.height == 0:
                return False

            y = alloc.y
            height = alloc.height
            page_size = adj.get_page_size()
            current_value = adj.get_value()

            visible_top = current_value
            visible_bottom = current_value + page_size

            if y < visible_top:

                adj.set_value(y)
            elif y + height > visible_bottom:

                new_value = y + height - page_size
                adj.set_value(new_value)
            return False
        GLib.idle_add(scroll)

    def use_selected_item(self, paste_into_window: bool = False):
        """Use (paste) the selected clipboard item"""
        children = self.viewport.get_children()
        if not children or self.selected_index == -1 or self.selected_index >= len(self._displayed_items):
            return

        item_line = self._displayed_items[self.selected_index]
        item_id = item_line.split('\t', 1)[0]
        self.paste_item(item_id, paste_into_window=paste_into_window)

    def delete_selected_item(self):
        """Delete the selected clipboard item"""
        children = self.viewport.get_children()
        if not children or self.selected_index == -1:
            return

        if self.selected_index >= len(self._displayed_items):
            return
        item_line = self._displayed_items[self.selected_index]
        item_id = item_line.split('\t', 1)[0]
        self.delete_item(item_id)

    def on_item_key_press(self, widget, event, item_id):
        """Handle key press events on clipboard items"""
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.paste_item(
                item_id,
                paste_into_window=bool(event.state & Gdk.ModifierType.SHIFT_MASK),
            )
            return True
        return False

    def on_item_button_press(self, _widget, event, item_id):
        """Paste a clicked item immediately when Shift is held."""
        if (
            event.button == 1
            and bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        ):
            self.paste_item(item_id, paste_into_window=True)
            return True
        return False

    def on_item_pointer_enter(self, _widget, _event, item_id):
        """Select and remember the item under the pointer for Shift+Enter."""
        self._hovered_item_id = item_id
        for index, item_line in enumerate(self._displayed_items):
            if item_line.split("\t", 1)[0] == item_id:
                self.update_selection(index)
                break
        return False

    def on_item_pointer_leave(self, _widget, event):
        """Forget the hovered item once the pointer leaves its button."""
        if event.detail != Gdk.NotifyType.INFERIOR:
            self._hovered_item_id = None
        return False

    def __del__(self):
        """Clean up temporary files on destruction"""
        try:
            if hasattr(self, 'tmp_dir') and os.path.exists(self.tmp_dir):
                import shutil
                shutil.rmtree(self.tmp_dir)
            self.image_cache.clear()
        except Exception as e:
            print(f"Error cleaning up temporary files: {e}", file=sys.stderr)
