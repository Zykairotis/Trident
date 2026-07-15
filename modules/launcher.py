import json
import math
import os
import re
import subprocess

import numpy as np
from fabric.utils import (DesktopApp, exec_shell_command_async,
                          get_desktop_applications)
from fabric.utils.helpers import get_relative_path
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.entry import Entry
from fabric.widgets.image import Image
from fabric.widgets.label import Label
from fabric.widgets.scrolledwindow import ScrolledWindow
from gi.repository import Gdk, GLib, Gtk

import config.data as data
import modules.icons as icons
from modules.dock import Dock
from modules.updater import run_updater
from utils.conversion import Conversion

tooltip_settings = f"<b>Open {data.APP_NAME_CAP} Settings</b>"
tooltip_close = "<b>Close</b>"

class AppLauncher(Box):
    def __init__(self, notch, apps=None, **kwargs):
        super().__init__(
            name="app-launcher",
            visible=False,
            all_visible=False,
            **kwargs,
        )
        self.add_style_class("glass-launcher")

        self.notch = notch
        self.selected_index = -1

        # Desktop metadata is cheap; GTK rows and icon pixbufs are not. Keep the
        # complete searchable index, but only instantiate rows when displayed.
        self._filter_handler = 0
        self._pending_query = ""
        self._view_mode = "apps"
        # Keep the animated tree small; more results stream in as the user scrolls.
        self._page_size = 12
        self._render_limit = self._page_size
        self._app_rows = []
        self._matched_rows = []
        self._visible_buttons = []
        self._button_apps = {}
        self._all_apps = sorted(
            apps if apps is not None else get_desktop_applications(),
            key=lambda app: (app.display_name or app.name or "").casefold(),
        )
        self._app_rows = [
            [
                app,
                None,
                " ".join(
                    filter(
                        None,
                        (app.display_name, app.name, app.generic_name, app.description),
                    )
                ).casefold(),
            ]
            for app in self._all_apps
        ]


        self.converter = Conversion()
        self.calc_history_path = f"{data.CACHE_DIR}/calc.json"
        if os.path.exists(self.calc_history_path):
            with open(self.calc_history_path, "r") as f:
                self.calc_history = json.load(f)
        else:
            self.calc_history = []
        
        self.conversion_history_path = f"{data.CACHE_DIR}/conversion.json"
        if os.path.exists(self.conversion_history_path):
            with open(self.conversion_history_path, "r") as f:
                self.conversion_history = json.load(f)
        else:
            self.conversion_history = []

        self.apps_viewport = Box(name="viewport", spacing=2, orientation="v")
        self.history_viewport = Box(name="history-viewport", spacing=2, orientation="v")
        self.viewport = self.apps_viewport

        self.empty_state = Box(
            name="launcher-empty-state",
            orientation="v",
            spacing=6,
            visible=False,
            children=[
                Label(name="launcher-empty-icon", markup=icons.apps),
                Label(name="launcher-empty-title", label="No matching applications"),
                Label(
                    name="launcher-empty-copy",
                    label="Try another name or a pattern like /firefox|zen/",
                ),
            ],
        )
        self.apps_viewport.add(self.empty_state)

        self.search_entry = Entry(
            name="search-entry",
            placeholder="Search apps  ·  /regex/  ·  = calc  ·  ; convert",
            h_expand=True,
            h_align="fill",
            notify_text=self.notify_text,
            on_activate=lambda entry, *_: self.on_search_entry_activate(entry.get_text()),
            on_key_press_event=self.on_search_entry_key_press,
        )
        self.search_entry.props.xalign = 0
        self.search_entry.set_icon_from_icon_name(
            Gtk.EntryIconPosition.PRIMARY, "system-search-symbolic"
        )

        self.scrolled_window = ScrolledWindow(
            name="scrolled-window",
            spacing=6,
            h_expand=True,
            v_expand=True,
            h_align="fill",
            v_align="fill",
            child=self.viewport,
            propagate_width=False,
            propagate_height=False,
        )
        self.scrolled_window.get_vadjustment().connect(
            "value-changed", self._on_scroll
        )

        self.header_box = Box(
            name="launcher-search-row",
            spacing=10,
            orientation="h",
            children=[
                Button(
                    name="config-button",
                    tooltip_markup=tooltip_settings,
                    child=Label(name="config-label", markup=icons.config),
                    on_clicked=lambda *_: (exec_shell_command_async(f"python {get_relative_path('../config/config.py')}"), self.close_launcher()),
                ),
                self.search_entry,
                Button(
                    name="close-button",
                    tooltip_markup=tooltip_close,
                    child=Label(name="close-label", markup=icons.cancel),
                    tooltip_text="Exit",
                    on_clicked=lambda *_: self.close_launcher()
                ),
            ],
        )

        self.launcher_box = Box(
            name="launcher-box",
            spacing=8,
            h_expand=True,
            orientation="v",
            children=[
                self.header_box,
                self.scrolled_window,
                Label(
                    name="launcher-hint",
                    markup="<b>↑↓</b> select   <b>↵</b> open   <b>⇧↵</b> pin   <b>esc</b> close",
                    h_align="center",
                ),
            ],
        )

        self.resize_viewport()

        self.add(self.launcher_box)
        self.show_all()
        self.empty_state.set_visible(False)
        # Prime only the first viewport so the first open has no visual pop-in.
        self._apply_app_filter(reset_selection=False)

    def close_launcher(self):
        self.prepare_close()
        self.notch.close_notch()

    def open_launcher(self):
        self._render_limit = self._page_size
        if self.search_entry.get_text():
            self.search_entry.set_text("")
        self.arrange_viewport("")
        

        def clear_selection():

            entry = self.search_entry
            if entry.get_text():
                pos = len(entry.get_text())
                entry.set_position(pos)
                entry.select_region(pos, pos)
            return False
        

        GLib.idle_add(clear_selection)

    def ensure_initialized(self):
        """Make sure the launcher is initialized with apps list before opening"""
        return bool(self._app_rows)

    def arrange_viewport(self, query: str = ""):
        if query.startswith("="):

            self.update_calculator_viewport()
            return
        if query.startswith(";"):
            # In conversion mode, update history view once (not per keystroke)
            self.update_conversion_viewport()
            return
        self._pending_query = query.strip().casefold()
        self._render_limit = self._page_size
        self._show_viewport(self.apps_viewport, "apps")
        self._apply_app_filter()

    def _show_viewport(self, viewport, mode):
        if self.viewport is viewport:
            self._view_mode = mode
            return

        current_child = self.scrolled_window.get_child()
        if current_child is not None:
            self.scrolled_window.remove(current_child)
        self.scrolled_window.add(viewport)
        self.viewport = viewport
        self._view_mode = mode
        viewport.show_all()

    def _apply_app_filter(self, reset_selection=True):
        if self._view_mode != "apps":
            return False

        if reset_selection:
            self._clear_selection()
        query = self._pending_query
        regex_query = None
        if len(query) >= 2 and query.startswith("/") and query.endswith("/"):
            try:
                regex_query = re.compile(query[1:-1], re.IGNORECASE)
            except re.error:
                # An incomplete/invalid pattern remains usable as literal text.
                regex_query = None

        if regex_query is not None:
            matched = [row for row in self._app_rows if regex_query.search(row[2])]
        else:
            tokens = query.split()
            matched = [
                row
                for row in self._app_rows
                if all(token in row[2] for token in tokens)
            ]
        rendered = matched[: self._render_limit]
        for position, row in enumerate(rendered, start=1):
            app, button, _haystack = row
            if button is None:
                button = self.bake_application_slot(app)
                row[1] = button
                self._button_apps[button] = app
                self.apps_viewport.add(button)
            self.apps_viewport.reorder_child(button, position)

        rendered_buttons = {row[1] for row in rendered}
        for _app, button, _haystack in self._app_rows:
            if button is None:
                continue
            should_render = button in rendered_buttons
            if button.get_visible() != should_render:
                button.set_visible(should_render)

        self._matched_rows = matched
        self._visible_buttons = [row[1] for row in rendered]
        self.empty_state.set_visible(not matched)
        if reset_selection and self._pending_query and self._visible_buttons:
            self.update_selection(0)
        return False

    def _on_scroll(self, adjustment):
        if self._view_mode != "apps" or not self._matched_rows:
            return
        remaining = adjustment.get_upper() - (
            adjustment.get_value() + adjustment.get_page_size()
        )
        if remaining < 120 and self._render_limit < len(self._matched_rows):
            self._render_limit += self._page_size
            self._apply_app_filter(reset_selection=False)

    def prepare_close(self):
        """Keep GTK's close transition small even after a long scroll."""
        self._clear_selection()
        self._render_limit = self._page_size
        self._apply_app_filter(reset_selection=False)

    def _clear_selection(self):
        buttons = self._current_buttons()
        if 0 <= self.selected_index < len(buttons):
            buttons[self.selected_index].get_style_context().remove_class("selected")
        self.selected_index = -1

    def _current_buttons(self):
        if self._view_mode == "apps":
            return self._visible_buttons
        return self.viewport.get_children()

    def resize_viewport(self):
        self.scrolled_window.set_min_content_width(
            self.viewport.get_allocation().width
        )
        return False

    def bake_application_slot(self, app: DesktopApp, **kwargs) -> Button:
        button = Button(
            name="slot-button",
            child=Box(
                name="slot-box",
                orientation="h",
                spacing=9,
                children=[
                    Image(name="app-icon", pixbuf=app.get_icon_pixbuf(size=28), h_align="start"),
                    Box(
                        name="app-copy",
                        orientation="v",
                        h_expand=True,
                        children=[
                            Label(
                                name="app-label",
                                label=app.display_name or "Unknown",
                                ellipsization="end",
                                h_align="start",
                            ),
                            Label(
                                name="app-desc",
                                label=app.description or app.generic_name or "Application",
                                ellipsization="end",
                                h_align="start",
                            ),
                        ],
                    ),
                    Label(name="app-action", markup=icons.chevron_right),
                ],
            ),
            tooltip_text=app.description,
            on_clicked=lambda *_: (app.launch(), self.close_launcher()),
            **kwargs,
        )
        return button

    def update_selection(self, new_index: int):
        buttons = self._current_buttons()
        if self.selected_index != -1 and self.selected_index < len(buttons):
            current_button = buttons[self.selected_index]
            current_button.get_style_context().remove_class("selected")

        if new_index != -1 and new_index < len(buttons):
            new_button = buttons[new_index]
            new_button.get_style_context().add_class("selected")
            self.selected_index = new_index
            self.scroll_to_selected(new_button)
        else:
            self.selected_index = -1

    def scroll_to_selected(self, button):
        def scroll():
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

    def on_search_entry_activate(self, text):
        if text.startswith("="):

            if self.selected_index == -1:
                self.evaluate_calculator_expression(text)
            return
        if text.startswith(";"):
            # If in conversion mode and no history item is selected, evaluate it.
            if self.selected_index == -1:
                self.evaluate_conversion_expression(text)
            return
        match text:
            case ":w":
                self.notch.open_notch("wallpapers")
            case ":d":
                self.notch.open_notch("dashboard")
            case ":p":
                self.notch.open_notch("power")
            case ":update":
                GLib.idle_add(lambda: run_updater(force=True))
            case _:
                children = self._current_buttons()
                if children:

                    if text.strip() == "" and self.selected_index == -1:
                        return
                    selected_index = self.selected_index if self.selected_index != -1 else 0
                    if 0 <= selected_index < len(children):
                        children[selected_index].clicked()

    def on_search_entry_key_press(self, widget, event):
        text = widget.get_text()
        

        if text.startswith("="):
            if event.keyval == Gdk.KEY_Down:
                self.move_selection(1)
                return True
            elif event.keyval == Gdk.KEY_Up:
                self.move_selection(-1)
                return True
            elif event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):

                if self.selected_index != -1 and self.selected_index < len(self.calc_history):
                    if event.state & Gdk.ModifierType.SHIFT_MASK:

                        self.delete_selected_calc_history()
                    else:

                        selected_text = self.calc_history[self.selected_index]
                        self.copy_text_to_clipboard(selected_text)

                        self.selected_index = -1
                else:

                    self.selected_index = -1

                    self.evaluate_calculator_expression(text)
                return True
            elif event.keyval == Gdk.KEY_Escape:
                self.close_launcher()
                return True
            return False
        if text.startswith(";"):
            if event.keyval == Gdk.KEY_Down:
                self.move_selection(1)
                return True
            elif event.keyval == Gdk.KEY_Up:
                self.move_selection(-1)
                return True
            elif event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                # In conversion mode, if a history item is highlighted:
                if self.selected_index != -1 and self.selected_index < len(self.conversion_history):
                    if event.state & Gdk.ModifierType.SHIFT_MASK:
                        # Shift+Enter deletes the selected calculator history item
                        self.delete_selected_conversion_history()
                    else:
                        # Normal Enter copies the result
                        selected_text = self.conversion_history[self.selected_index]
                        self.copy_text_to_clipboard(selected_text)
                        # Clear selection so new expressions are evaluated on further Return presses
                        self.selected_index = -1
                else:
                    # Force reset selection index
                    self.selected_index = -1
                    # No item selected, evaluate the expression
                    self.evaluate_conversion_expression(text)
                return True
            elif event.keyval == Gdk.KEY_Escape:
                self.close_launcher()
                return True
            return False
        else:

            if event.keyval == Gdk.KEY_Down:
                self.move_selection(1)
                return True
            elif event.keyval == Gdk.KEY_Up:
                self.move_selection(-1)
                return True
            elif event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and (event.state & Gdk.ModifierType.SHIFT_MASK):

                self.add_selected_app_to_dock()
                return True
            elif event.keyval == Gdk.KEY_Escape:
                self.close_launcher()
                return True
            return False

    def notify_text(self, entry, *_):
        """Handle text changes in the search entry"""
        text = entry.get_text()
        if self._filter_handler:
            GLib.source_remove(self._filter_handler)
            self._filter_handler = 0

        if text.startswith("="):
            self.update_calculator_viewport()
            self.selected_index = -1
        elif text.startswith(";"):
            self.update_conversion_viewport()
            self.selected_index = -1
        else:
            # Coalesce fast key repeats into one layout pass.
            self._filter_handler = GLib.timeout_add(
                35, self._run_pending_filter, text
            )

    def _run_pending_filter(self, text):
        self._filter_handler = 0
        self.arrange_viewport(text)
        return False

    def add_selected_app_to_dock(self):
        """Adds the currently selected application to the dock.json file with comprehensive metadata."""
        children = self._current_buttons()
        if not children or self.selected_index == -1 or self.selected_index >= len(children):
            return

        selected_button = children[self.selected_index]
        selected_app = self._button_apps.get(selected_button)
        if not selected_app:
            return

        app_data = {k: v for k, v in {
            "name": selected_app.name,
            "display_name": selected_app.display_name,
            "window_class": selected_app.window_class,
            "executable": selected_app.executable,
            "command_line": selected_app.command_line,
            "icon_name": selected_app.icon_name
        }.items() if v is not None}

        config_path = get_relative_path("../config/dock.json")
        try:
            with open(config_path, "r") as file:
                data = json.load(file)
        except (FileNotFoundError, json.JSONDecodeError):
            data = {"pinned_apps": []}

        already_pinned = False
        for pinned_app in data.get("pinned_apps", []):
            if isinstance(pinned_app, dict) and pinned_app.get("name") == app_data["name"]:
                already_pinned = True

                pinned_app.update(app_data)
                break
            elif isinstance(pinned_app, str) and pinned_app == app_data["name"]:
                already_pinned = True

                data["pinned_apps"].remove(pinned_app)
                data["pinned_apps"].append(app_data)
                break

        if not already_pinned:
            data.setdefault("pinned_apps", []).append(app_data)
        

        with open(config_path, "w") as file:
            json.dump(data, file, indent=4)
            

        Dock.notify_config_change()

    def move_selection(self, delta: int):
        children = self._current_buttons()
        if not children:
            return

        if self.selected_index == -1 and delta == 1:
            new_index = 0
        else:
            new_index = self.selected_index + delta
        new_index = max(0, min(new_index, len(children) - 1))
        self.update_selection(new_index)

    def save_calc_history(self):
        with open(self.calc_history_path, "w") as f:
            json.dump(self.calc_history, f)

    def save_conversion_history(self):
        with open(self.conversion_history_path, "w") as f:
            json.dump(self.conversion_history, f)

    def evaluate_calculator_expression(self, text: str):

        print(f"Evaluating calculator expression: {text}")
        

        expr = text.lstrip("=").strip()
        if not expr:
            return
            

        replacements = {
            "^": "**",
            "×": "*",
            "÷": "/",
            "π": "np.pi",
            "pi": "np.pi",
            "e": "np.e",
            "sin(": "np.sin(",
            "cos(": "np.cos(",
            "tan(": "np.tan(",
            "log(": "np.log10(",
            "ln(": "np.log(",
            "sqrt(": "np.sqrt(",
            "abs(": "np.abs(",
            "exp(": "np.exp("
        }
        

        for old, new in replacements.items():
            expr = expr.replace(old, new)
            

        expr = re.sub(r'(\d+)!', r'np.factorial(\1)', expr)
        

        for old, new in [("[", "("), ("]", ")"), ("{", "("), ("}", ")")]:
            expr = expr.replace(old, new)
            

        safe_dict = {
            'np': np,
            'math': math,
            'arange': np.arange,
            'linspace': np.linspace,
            'array': np.array
        }
        
        try:

            result = eval(expr, {"__builtins__": None}, safe_dict)
            

            if isinstance(result, np.ndarray):
                if result.size > 10:
                    result_str = f"Array of shape {result.shape}"
                else:
                    result_str = str(result)
            elif isinstance(result, (int, float, np.number)):

                if isinstance(result, (int, np.integer)) or result.is_integer():
                    result_str = str(int(result))
                else:
                    result_str = f"{float(result):.10g}"
            else:
                result_str = str(result)
                
        except Exception as e:
            result_str = f"Error: {str(e)}"
            

        self.calc_history.insert(0, f"{text} => {result_str}")
        self.save_calc_history()
        self.update_calculator_viewport()

    def evaluate_conversion_expression(self, text: str):
        print(f"Evaluating conversion expression: {text}")
        expr = text.lstrip(";").strip()
        if not expr:
            return

        try:
            result_value, result_type = self.converter.parse_input_and_convert(expr)
            if result_type is None:
                result_str = f"{result_value:.2f}"
            else:
                result_str = f"{result_value:.2f} {result_type}"
        except:
            result_str = "Error: Invalid conversion expression"
        
        # Format the result based on its type
        
        self.conversion_history.insert(0, f"{text} => {result_str}")
        self.save_conversion_history()
        self.update_conversion_viewport()
        
    def update_calculator_viewport(self):
        self._show_viewport(self.history_viewport, "calculator")
        self.history_viewport.children = []
        for item in self.calc_history:
            btn = self.create_calc_history_button(item)
            self.history_viewport.add(btn)

        self.result_count.set_label(f"{len(self.calc_history)} CALCULATIONS")
        self.history_viewport.show_all()

        if self.selected_index >= len(self.calc_history):
            self.selected_index = -1
    
    def update_conversion_viewport(self):
        self._show_viewport(self.history_viewport, "conversion")
        self.history_viewport.children = []
        for item in self.conversion_history:
            btn = self.create_conversion_history_button(item)
            self.history_viewport.add(btn)
        self.result_count.set_label(f"{len(self.conversion_history)} CONVERSIONS")
        self.history_viewport.show_all()
        # Don't reset selection index here automatically
        # Ensure selection state stays valid
        if self.selected_index >= len(self.conversion_history):
            self.selected_index = -1

    def create_calc_history_button(self, text: str) -> Button:

        if "=>" in text:
            parts = text.split("=>")
            expression = parts[0].strip()
            result = parts[1].strip()
            

            display_text = text
            if len(result) > 50:
                display_text = f"{expression} => {result[:47]}..."
                
            btn = Button(
                name="slot-button",
                child=Box(
                    name="calc-slot-box",
                    orientation="h",
                    spacing=10,
                    children=[
                        Label(
                            name="calc-label",
                            label=display_text,
                            ellipsization="end",
                            v_align="center",
                            h_align="center",
                        ),
                    ],
                ),
                tooltip_text=text,
                on_clicked=lambda *_: self.copy_text_to_clipboard(text),
            )
        else:

            btn = Button(
                name="slot-button",
                child=Box(
                    name="calc-slot-box",
                    orientation="h",
                    spacing=10,
                    children=[
                        Label(
                            name="calc-label",
                            label=text,
                            ellipsization="end",
                            v_align="center",
                            h_align="center",
                        ),
                    ],
                ),
                tooltip_text=text,
                on_clicked=lambda *_: self.copy_text_to_clipboard(text),
            )
        return btn

    def create_conversion_history_button(self, text: str) -> Button:
        # Parse the result to create a more readable display
        if "=>" in text:
            parts = text.split("=>")
            expression = parts[0].strip()
            result = parts[1].strip()
            
            # For very long results, truncate for display but keep full in tooltip
            display_text = text
            if len(result) > 50:  # Truncate long results
                display_text = f"{expression} => {result[:47]}..."
                
            btn = Button(
                name="slot-button",  # reuse existing CSS styling
                child=Box(
                    name="calc-slot-box",
                    orientation="h",
                    spacing=10,
                    children=[
                        Label(
                            name="calc-label",
                            label=display_text,
                            ellipsization="end",
                            v_align="center",
                            h_align="center",
                        ),
                    ],
                ),
                tooltip_text=text,
                on_clicked=lambda *_: self.copy_text_to_clipboard(text),
            )
        else:
            # Fallback for non-calculation entries
            btn = Button(
                name="slot-button",
                child=Box(
                    name="calc-slot-box",
                    orientation="h",
                    spacing=10,
                    children=[
                        Label(
                            name="calc-label",
                            label=text,
                            ellipsization="end",
                            v_align="center",
                            h_align="center",
                        ),
                    ],
                ),
                tooltip_text=text,
                on_clicked=lambda *_: self.copy_text_to_clipboard(text),
            )
        return btn
    
    def copy_text_to_clipboard(self, text: str):

        parts = text.split("=>", 1)
        copy_text = parts[1].strip() if len(parts) > 1 else text
        try:
            subprocess.run(["wl-copy"], input=copy_text.encode(), check=True)
        except subprocess.CalledProcessError as e:
            print(f"Clipboard copy failed: {e}")

    def delete_selected_calc_history(self):
        if self.selected_index != -1 and self.selected_index < len(self.calc_history):

            current_index = self.selected_index
            

            del self.calc_history[current_index]
            self.save_calc_history()
            

            new_index = 0 if current_index == 0 else current_index - 1
            

            self.selected_index = -1
            

            self.update_calculator_viewport()
            

            if len(self.calc_history) > 0:
                self.update_selection(min(new_index, len(self.calc_history) - 1))

    def delete_selected_conversion_history(self):
        if self.selected_index != -1 and self.selected_index < len(self.conversion_history):
            # Store the current index before deletion
            current_index = self.selected_index
            
            # Delete the item
            del self.conversion_history[current_index]
            self.save_conversion_history()
            
            # Determine the new selection index
            # If we deleted the first item, stay at index 0
            # Otherwise, move to the previous item
            new_index = 0 if current_index == 0 else current_index - 1
            
            # Reset selection before updating viewport
            self.selected_index = -1
            
            # Update the viewport
            self.update_conversion_viewport()
            
            # If we still have items, select the determined index
            if len(self.conversion_history) > 0:
                self.update_selection(min(new_index, len(self.conversion_history) - 1))
