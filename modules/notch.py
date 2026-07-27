import json
from dataclasses import dataclass

from fabric.hyprland.widgets import get_hyprland_connection
from fabric.utils.helpers import get_desktop_applications, get_relative_path
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.centerbox import CenterBox
from fabric.widgets.image import Image
from fabric.widgets.label import Label
from fabric.widgets.overlay import Overlay
from fabric.widgets.revealer import Revealer
from fabric.widgets.stack import Stack
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

import config.data as data
from modules.cliphist import ClipHistory
from modules.corners import MyCorner
from modules.dashboard import Dashboard
from modules.emoji import EmojiPicker
from modules.launcher import AppLauncher
from modules.overview import Overview
from modules.player import PlayerSmall
from modules.power import PowerMenu
from modules.tmux import TmuxManager
from modules.tools import Toolbox
from utils.icon_resolver import IconResolver
from utils.occlusion import check_occlusion
from widgets.wayland import WaylandWindow as Window

ACTIVE_TITLE_SPINNERS = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏◐◓◑◒|/-\\"
ACTIVE_TITLE_MAX_CHARS = 30
ACTIVE_WINDOW_ICON_SIZE = 20


@dataclass(frozen=True)
class FocusReturnTarget:
    address: str
    class_name: str
    workspace_id: int
    xwayland: bool
    generation: int


class Notch(Window):
    def __init__(self, **kwargs):
        is_panel_vertical = False
        if data.PANEL_THEME == "Panel":
            is_panel_vertical = data.VERTICAL

        anchor_val = "top"
        revealer_transition_type = "slide-down"

        if data.PANEL_THEME == "Notch":
            anchor_val = "top"
            revealer_transition_type = "slide-down"
        elif data.PANEL_THEME == "Panel":
            if is_panel_vertical:
                if data.BAR_POSITION == "Left":
                    match data.PANEL_POSITION:
                        case "Start":
                            anchor_val = "left top"
                            revealer_transition_type = "slide-right"
                        case "Center":
                            anchor_val = "left"
                            revealer_transition_type = "slide-right"
                        case "End":
                            anchor_val = "left bottom"
                            revealer_transition_type = "slide-right"
                        case _:
                            anchor_val = "left"
                            revealer_transition_type = "slide-right"
                elif data.BAR_POSITION == "Right":
                    match data.PANEL_POSITION:
                        case "Start":
                            anchor_val = "right top"
                            revealer_transition_type = "slide-left"
                        case "Center":
                            anchor_val = "right"
                            revealer_transition_type = "slide-left"
                        case "End":
                            anchor_val = "right bottom"
                            revealer_transition_type = "slide-left"
                        case _:
                            anchor_val = "right"
                            revealer_transition_type = "slide-left"
            else:
                if data.BAR_POSITION == "Top":
                    match data.PANEL_POSITION:
                        case "Start":
                            anchor_val = "top left"
                            revealer_transition_type = "slide-down"
                        case "Center":
                            anchor_val = "top"
                            revealer_transition_type = "slide-down"
                        case "End":
                            anchor_val = "top right"
                            revealer_transition_type = "slide-down"
                        case _:
                            anchor_val = "top"
                            revealer_transition_type = "slide-down"
                elif data.BAR_POSITION == "Bottom":
                    match data.PANEL_POSITION:
                        case "Start":
                            anchor_val = "bottom left"
                            revealer_transition_type = "slide-up"
                        case "Center":
                            anchor_val = "bottom"
                            revealer_transition_type = "slide-up"
                        case "End":
                            anchor_val = "bottom right"
                            revealer_transition_type = "slide-up"
                        case _:
                            anchor_val = "bottom"
                            revealer_transition_type = "slide-up"

        default_top_anchor_margin_str = "-40px 8px 8px 8px"
        pills_margin_top_str = "-40px 0px 0px 0px"
        dense_edge_margin_top_str = "-46px 0px 0px 0px"
        current_margin_str = ""

        if data.PANEL_THEME == "Panel":
            current_margin_str = "0px 0px 0px 0px"
        else:
            if data.VERTICAL:
                current_margin_str = "0px 0px 0px 0px"
            else:
                if data.BAR_POSITION == "Bottom":
                    current_margin_str = "0px 0px 0px 0px"
                else:
                    match data.BAR_THEME:
                        case "Pills":
                            current_margin_str = pills_margin_top_str
                        case "Dense" | "Edge":
                            current_margin_str = dense_edge_margin_top_str
                        case _:
                            current_margin_str = default_top_anchor_margin_str

        super().__init__(
            name="notch",
            title="trident-notch",
            layer="top",
            anchor=anchor_val,
            margin=current_margin_str,
            keyboard_mode="none",
            exclusivity="none" if data.PANEL_THEME == "Notch" else "normal",
            visible=True,
            all_visible=True,
        )
        if data.GLASS_ENABLED:
            self.add_style_class("glass-enabled")

        self._typed_chars_buffer = ""
        self._launcher_transitioning = False
        self._launcher_transition_timeout = None

        self.bar = kwargs.get("bar", None)
        self.agent_deck = kwargs.get("agent_deck")
        self.is_hovered = False
        self._prevent_occlusion = False
        self._occlusion_timer_id = None
        self._current_window_class = ""
        self._window_icon_cache = {}
        self._active_title = ""
        self._pending_active_title = ""
        self._active_title_timeout = None
        self._active_window_reconcile_timeout = None
        self._visualizer_resume_timeout = None

        self.icon_resolver = IconResolver()
        self._all_apps = get_desktop_applications()
        self.app_identifiers = self._build_app_identifiers_map()

        self.dashboard = Dashboard(notch=self, agent_deck=self.agent_deck)
        self.nhistory = self.dashboard.widgets.notification_history

        self.applet_stack = self.dashboard.widgets.applet_stack
        self.btdevices = self.dashboard.widgets.bluetooth
        self.nwconnections = self.dashboard.widgets.network_connections

        self.btdevices.set_visible(False)
        self.nwconnections.set_visible(False)

        self.launcher = AppLauncher(notch=self, apps=self._all_apps)
        self.overview = Overview()
        self.emoji = EmojiPicker(notch=self)
        self.power = PowerMenu(notch=self)
        self.tmux = TmuxManager(notch=self)
        self.cliphist = ClipHistory(notch=self)

        self.window_label = Label(
            name="notch-window-label",
            h_expand=True,
            h_align="fill",
        )

        self.window_icon = Image(
            name="notch-window-icon",
            icon_name="application-x-executable",
            icon_size=ACTIVE_WINDOW_ICON_SIZE,
            size=(ACTIVE_WINDOW_ICON_SIZE, ACTIVE_WINDOW_ICON_SIZE),
            h_align="center",
            v_align="center",
        )

        self._hyprland_connection = get_hyprland_connection()
        self._occlusion_refresh_id = None
        self.active_window = Button(
            name="hyprland-window",
            label="Desktop",
            h_expand=True,
            h_align="fill",
        )

        active_window_style = data.ACTIVE_WINDOW_STYLE.casefold().replace(" ", "-")
        is_archflow = active_window_style in ("archflow", "archflow-v2")
        is_archflow_v2 = active_window_style == "archflow-v2"
        self._compact_uses_app_name = is_archflow
        active_window_start = self.window_icon
        active_window_end = None
        if is_archflow:
            # A Gtk.Box packs a non-expanding child at its leading edge even
            # when the child requests centered alignment. Let the image own
            # the pill width so its artwork is centered inside the circle.
            self.window_icon.set_hexpand(True)
            active_window_start = Box(
                name="active-window-icon-pill",
                h_align="start" if is_archflow_v2 else "center",
                v_align="center",
                children=[self.window_icon],
            )

        if is_archflow_v2:
            self.active_window_box = Overlay(
                name="active-window-box",
                child=self.active_window,
                overlays=active_window_start,
                h_expand=True,
                h_align="fill",
                v_align="center",
            )
        elif active_window_style == "archflow":
            self.active_window_box = Box(
                name="active-window-box",
                orientation="h",
                spacing=8,
                h_expand=True,
                h_align="fill",
                v_align="center",
                children=[active_window_start, self.active_window],
            )
        else:
            self.active_window_box = CenterBox(
                name="active-window-box",
                h_expand=True,
                h_align="fill",
                start_children=active_window_start,
                center_children=self.active_window,
                end_children=active_window_end,
            )
        self.active_window_box.add_style_class(
            f"active-window-style-{active_window_style}"
        )

        self.active_window_box.connect(
            "button-press-event",
            lambda widget, event: (self.open_notch("dashboard"), False)[1],
        )

        # Busy terminals update their title constantly. Listen for the Hyprland
        # class payload and ignore title-only changes instead of querying IPC.
        self._hyprland_connection.connect(
            "event::activewindow", self._on_active_window_event
        )
        for event_name in (
            "workspacev2",
            "openwindow",
            "closewindow",
            "movewindowv2",
            "fullscreen",
            "monitoraddedv2",
            "monitorremoved",
            "focusedmonv2",
        ):
            self._hyprland_connection.connect(
                f"event::{event_name}", self._queue_occlusion_refresh
            )
        if not self._hyprland_connection.ready:
            self._hyprland_connection.connect(
                "event::ready", lambda *_: self._initialize_active_window()
            )

        self.active_window_label = self.active_window.get_children()[0]
        self.active_window_label.set_hexpand(True)
        self.active_window_label.set_halign(Gtk.Align.FILL)
        self.active_window_label.set_xalign(0.5)
        self.active_window_label.set_justify(Gtk.Justification.CENTER)
        self.active_window_label.set_single_line_mode(True)
        self.active_window_label.set_ellipsize(Pango.EllipsizeMode.END)
        # A size request is only a minimum in GTK. Without a natural-width cap,
        # long browser titles can stretch the entire compact notch.
        self.active_window_label.set_max_width_chars(ACTIVE_TITLE_MAX_CHARS)

        self.player_small = PlayerSmall(separated=active_window_style == "archflow")
        self.user_label = Label(
            name="compact-user", label=f"{data.USERNAME}@{data.HOSTNAME}"
        )
        self.user_label.set_hexpand(True)
        self.user_label.set_halign(Gtk.Align.FILL)
        self.user_label.set_xalign(0.5)
        self.user_label.set_justify(Gtk.Justification.CENTER)
        self.user_compact = self.user_label
        if is_archflow:
            self.player_small.add_style_class(
                f"active-window-style-{active_window_style}"
            )
            # Match the workspace group's 276x36 footprint across all three
            # compact states. The 190px spectrum leaves room for the 36px
            # icon pill, 8px gap, and media control inside the oval.
            self.player_small.cavalcade_box.set_size_request(190, 34)
            self.user_mark = Image(
                name="compact-user-mark",
                image_file=get_relative_path(
                    "../assets/active-window-styles/arch-hand.png"
                ),
                size=(28, 28),
                h_expand=True,
                h_align="center",
                v_align="center",
            )
            self.user_mark_pill = Box(
                name="compact-user-mark-pill",
                h_align="start" if is_archflow_v2 else "center",
                v_align="center",
                children=[self.user_mark],
            )
            self.user_label_pill = Box(
                name="compact-user-label-pill",
                h_expand=True,
                h_align="fill",
                v_align="center",
                children=[self.user_label],
            )
            if is_archflow_v2:
                self.user_compact = Overlay(
                    name="compact-user-box",
                    child=self.user_label_pill,
                    overlays=self.user_mark_pill,
                    h_expand=True,
                    h_align="fill",
                    v_align="center",
                )
            else:
                self.user_compact = Box(
                    name="compact-user-box",
                    orientation="h",
                    spacing=8,
                    h_expand=True,
                    h_align="fill",
                    v_align="center",
                    children=[self.user_mark_pill, self.user_label_pill],
                )

        self.player_small.mpris_manager.connect(
            "player-appeared",
            lambda *_: self.compact_stack.set_visible_child(self.player_small),
        )
        self.player_small.mpris_manager.connect(
            "player-vanished", self.on_player_vanished
        )

        self.compact_stack = Stack(
            name="notch-compact-stack",
            v_expand=True,
            h_expand=True,
            transition_type="slide-up-down",
            transition_duration=100,
            children=[
                self.user_compact,
                self.active_window_box,
                self.player_small,
            ],
        )

        self.compact_stack.set_visible_child(self.active_window_box)

        self.compact = Gtk.EventBox(name="notch-compact")
        self.compact.set_visible(True)
        self.compact.add(self.compact_stack)
        self.compact.add_events(
            Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.SMOOTH_SCROLL_MASK
        )
        self.compact.connect("scroll-event", self._on_compact_scroll)
        self.compact.connect(
            "button-press-event",
            lambda widget, event: (self.open_notch("dashboard"), False)[1],
        )
        self.compact.connect("enter-notify-event", self.on_button_enter)
        self.compact.connect("leave-notify-event", self.on_button_leave)

        self.tools = Toolbox(notch=self)
        self.stack = Stack(
            name="notch-content",
            v_expand=True,
            h_expand=True,
            style_classes=(
                ["invert"]
                if (not data.VERTICAL and data.BAR_THEME in ["Dense", "Edge"])
                and data.BAR_POSITION not in ["Bottom"]
                else []
            ),
            transition_type="crossfade",
            transition_duration=260,
            children=[
                self.compact,
                self.launcher,
                self.dashboard,
                self.overview,
                self.emoji,
                self.power,
                self.tools,
                self.tmux,
                self.cliphist,
            ],
        )
        self.stack.add_style_class("glass-shell")
        self.stack.add_style_class(
            f"active-window-style-{active_window_style}"
        )
        for page, style_class in (
            (self.launcher, "glass-launcher"),
            (self.dashboard, "glass-dashboard"),
            (self.overview, "glass-overview"),
            (self.emoji, "glass-emoji"),
            (self.power, "glass-power"),
            (self.tools, "glass-toolbox"),
            (self.tmux, "glass-tmux"),
            (self.cliphist, "glass-clipboard"),
        ):
            page.add_style_class(style_class)

        if data.PANEL_THEME == "Panel":
            self.stack.add_style_class("panel")

            self.stack.add_style_class(data.BAR_POSITION.lower())
            self.stack.add_style_class(data.PANEL_POSITION.lower())

        if is_panel_vertical or (
            data.PANEL_POSITION in ["Start", "End"] and data.PANEL_THEME == "Panel"
        ):
            self.compact.set_size_request(
                276 if is_archflow else 260,
                36 if is_archflow else 40,
            )
            self.launcher.set_size_request(360, 635)
            self.tmux.set_size_request(320, 635)
            self.cliphist.set_size_request(320, 635)
            self.dashboard.set_size_request(410, 900)

        else:
            self.compact.set_size_request(
                276 if is_archflow else 260,
                36 if is_archflow else 40,
            )
            self.launcher.set_size_request(500, 380)
            self.tmux.set_size_request(480, 244)
            self.cliphist.set_size_request(480, 244)
            self.dashboard.set_size_request(1093, 472)

        self.stack.set_interpolate_size(True)
        self.stack.set_homogeneous(False)

        self.corner_left = Box(
            name="notch-corner-left",
            orientation="v",
            h_align="start",
            children=[
                MyCorner("top-right"),
                Box(),
            ],
        )

        self.corner_right = Box(
            name="notch-corner-right",
            orientation="v",
            h_align="end",
            children=[
                MyCorner("top-left"),
                Box(),
            ],
        )

        self.notch_box = CenterBox(
            name="notch-box",
            orientation="h",
            h_align="center",
            v_align="center",
            start_children=None if is_archflow else self.corner_left,
            center_children=self.stack,
            end_children=None if is_archflow else self.corner_right,
        )

        self.notch_box.add_style_class(data.PANEL_THEME.lower())

        self.notch_revealer = Revealer(
            name="notch-revealer",
            transition_type=revealer_transition_type,
            transition_duration=250,
            child_revealed=True,
            child=self.notch_box,
        )

        self.notch_hover_area_event_box = Gtk.EventBox()
        self.notch_hover_area_event_box.add(self.notch_revealer)
        if data.PANEL_THEME == "Notch":
            self.notch_hover_area_event_box.connect(
                "enter-notify-event", self.on_notch_hover_area_enter
            )
            self.notch_hover_area_event_box.connect(
                "leave-notify-event", self.on_notch_hover_area_leave
            )
        self.notch_hover_area_event_box.set_size_request(-1, 1)

        self.notch_complete = Box(
            name="notch-complete",
            orientation="v" if is_panel_vertical else "h",
            children=[
                self.notch_hover_area_event_box,
            ],
        )

        self._is_notch_open = False
        self._focus_return_target = None
        self._focus_session_generation = 0
        self._focus_verify_source_id = None
        self._scrolling = False

        self.vert_comp_left = Box(name="vert-comp")
        self.vert_comp_right = Box(name="vert-comp")

        self.vert_comp = Box()

        match data.BAR_POSITION:
            case "Left":
                self.vert_comp = self.vert_comp_right
            case "Right":
                self.vert_comp = self.vert_comp_left

        match data.BAR_THEME:
            case "Pills":
                self.vert_comp.set_size_request(38, 0)
            case "Dense":
                self.vert_comp.set_size_request(50, 0)
            case "Edge":
                self.vert_comp.set_size_request(44, 0)
            case _:
                self.vert_comp.set_size_request(38, 0)

        if is_panel_vertical:
            self.vert_comp.set_size_request(1, 1)

        self.vert_comp.set_sensitive(False)

        self.notch_children = []

        if data.VERTICAL:
            self.notch_children = [
                self.vert_comp_left,
                self.notch_complete,
                self.vert_comp_right,
            ]
        else:
            self.notch_children = [
                self.notch_complete,
            ]

        self.notch_wrap = Box(
            name="notch-wrap",
            children=self.notch_children,
        )

        self.add(self.notch_wrap)
        self.show_all()

        self.add_keybinding("Escape", lambda *_: self.close_notch())
        self.add_keybinding("Ctrl Tab", lambda *_: self.dashboard.go_to_next_child())
        self.add_keybinding(
            "Ctrl Shift ISO_Left_Tab", lambda *_: self.dashboard.go_to_previous_child()
        )

        self._initialize_active_window()

        self.active_window.connect(
            "button-press-event",
            lambda widget, event: (self.open_notch("dashboard"), False)[1],
        )

        if data.PANEL_THEME != "Notch":
            for corner in [self.corner_left, self.corner_right]:
                corner.set_visible(False)

        if data.PANEL_THEME == "Notch" and data.BAR_POSITION != "Top":
            self._queue_occlusion_refresh()
        elif data.PANEL_THEME == "Notch":
            self.notch_revealer.set_reveal_child(True)
        else:
            self.notch_revealer.set_reveal_child(False)

        self.connect("key-press-event", self.on_key_press)

    def on_button_enter(self, widget, event):
        self.is_hovered = True
        window = widget.get_window()
        if window:
            window.set_cursor(Gdk.Cursor(Gdk.CursorType.HAND2))
        return True

    def on_button_leave(self, widget, event):
        if event.detail == Gdk.NotifyType.INFERIOR:
            return False

        self.is_hovered = False
        window = widget.get_window()
        if window:
            window.set_cursor(None)
        return True

    def on_notch_hover_area_enter(self, widget, event):
        """Handle hover enter for the entire notch area"""
        self.is_hovered = True
        if data.PANEL_THEME == "Notch" and data.BAR_POSITION != "Top":
            self.notch_revealer.set_reveal_child(True)
        return False

    def on_notch_hover_area_leave(self, widget, event):
        """Handle hover leave for the entire notch area"""

        if event.detail == Gdk.NotifyType.INFERIOR:
            return False

        self.is_hovered = False

        return False

    def _capture_input(self):
        self._release_input()
        self._hyprland_connection.send_command(
            "/keyword bind , escape, exec, sh -c \"fabric-cli exec trident 'notch.close_notch()'; hyprctl keyword unbind ', escape'\""
        )
        self._hyprland_connection.send_command(
            "/keyword bindn , mouse:272, exec, sh -c \"fabric-cli exec trident 'notch._release_keyboard()'; hyprctl keyword unbind ', mouse:272'\""
        )

    def _release_input(self):
        self._hyprland_connection.send_command("/keyword unbind , escape")
        self._hyprland_connection.send_command("/keyword unbind , mouse:272")

    def _claim_keyboard(self):
        self._capture_input()
        self.set_keyboard_mode("exclusive")

    def _release_keyboard(self):
        self.set_keyboard_mode("on-demand")

    def _capture_focus_return_target(self):
        if self._focus_return_target is not None:
            return
        if self._focus_verify_source_id is not None:
            GLib.source_remove(self._focus_verify_source_id)
            self._focus_verify_source_id = None
        self._focus_session_generation += 1
        try:
            reply = self._hyprland_connection.send_command("j/activewindow").reply
            client = json.loads(reply.decode())
            address = client.get("address", "")
            if not address:
                return
            self._focus_return_target = FocusReturnTarget(
                address=address,
                class_name=(client.get("class") or "").casefold(),
                workspace_id=client.get("workspace", {}).get("id", 0),
                xwayland=bool(client.get("xwayland", False)),
                generation=self._focus_session_generation,
            )
        except (AttributeError, TypeError, ValueError, json.JSONDecodeError):
            self._focus_return_target = None

    def _restore_focus_return_target(self, after_focus=None):
        target = self._focus_return_target
        if target is None:
            if after_focus:
                after_focus(None)
            return
        if self._focus_verify_source_id is not None:
            GLib.source_remove(self._focus_verify_source_id)
            self._focus_verify_source_id = None
        self._hyprland_connection.send_command(
            f"/dispatch focuswindow address:{target.address}"
        )
        attempts = 0

        def verify():
            nonlocal attempts
            attempts += 1
            if target.generation != self._focus_session_generation:
                self._focus_verify_source_id = None
                return False
            try:
                reply = self._hyprland_connection.send_command("j/activewindow").reply
                active = json.loads(reply.decode()).get("address", "")
            except (AttributeError, TypeError, ValueError, json.JSONDecodeError):
                active = ""
            if active == target.address or attempts >= 20:
                self._focus_verify_source_id = None
                self._focus_return_target = None
                if after_focus:
                    # Always hand off after the focus attempt. Clip-history paste
                    # re-focuses the target itself; skipping here made Shift+Enter
                    # silently do nothing when verify timed out.
                    focused = active == target.address
                    delay_ms = 400 if focused else 120
                    GLib.timeout_add(
                        delay_ms, lambda: (after_focus(target), False)[1]
                    )
                return False
            return True

        self._focus_verify_source_id = GLib.timeout_add(20, verify)

    def close_notch(self, *, restore_focus=True, after_focus=None):
        self._release_input()
        if self.stack.get_visible_child() == self.launcher:
            self.launcher.prepare_close()
        if self.stack.get_visible_child() == self.cliphist:
            self.cliphist.cancel_pending()
        self.set_keyboard_mode("on-demand")
        self.notch_box.remove_style_class("open")
        self.stack.remove_style_class("open")

        self.bar.revealer_right.set_reveal_child(True)
        self.bar.revealer_left.set_reveal_child(True)
        self.applet_stack.set_visible_child(self.nhistory)
        self._is_notch_open = False
        self.stack.set_visible_child(self.compact)
        GLib.idle_add(self._flush_active_title)
        self._schedule_active_window_reconcile()
        if self._visualizer_resume_timeout is not None:
            GLib.source_remove(self._visualizer_resume_timeout)
        self._visualizer_resume_timeout = GLib.timeout_add(
            self.stack.get_transition_duration(), self._resume_compact_visualizer
        )
        if data.PANEL_THEME != "Notch":
            self.notch_revealer.set_reveal_child(False)
        if restore_focus:
            GLib.idle_add(self._restore_focus_return_target, after_focus)

    def open_notch(self, widget_name: str):
        if self._visualizer_resume_timeout is not None:
            GLib.source_remove(self._visualizer_resume_timeout)
            self._visualizer_resume_timeout = None
        self.player_small.set_visualizer_enabled(False)
        self.notch_revealer.set_reveal_child(True)
        self.notch_box.add_style_class("open")
        self.stack.add_style_class("open")
        current_stack_child = self.stack.get_visible_child()
        is_dashboard_currently_visible = current_stack_child == self.dashboard

        if widget_name == "network_applet":
            if is_dashboard_currently_visible:
                if (
                    self.dashboard.stack.get_visible_child() == self.dashboard.widgets
                    and self.applet_stack.get_visible_child() == self.nwconnections
                ):
                    self.close_notch()
                    return

                self._capture_focus_return_target()
                self._claim_keyboard()
                self.dashboard.go_to_section("widgets")
                self.applet_stack.set_visible_child(self.nwconnections)
                return

        elif widget_name == "bluetooth":
            if is_dashboard_currently_visible:
                if (
                    self.dashboard.stack.get_visible_child() == self.dashboard.widgets
                    and self.applet_stack.get_visible_child() == self.btdevices
                ):
                    self.close_notch()
                    return

                self._capture_focus_return_target()
                self._claim_keyboard()
                self.dashboard.go_to_section("widgets")
                self.applet_stack.set_visible_child(self.btdevices)
                return

        elif widget_name == "dashboard":
            if is_dashboard_currently_visible:
                if (
                    self.dashboard.stack.get_visible_child() == self.dashboard.widgets
                    and self.applet_stack.get_visible_child() == self.nhistory
                ):
                    self.close_notch()
                    return

                self._capture_focus_return_target()
                self._claim_keyboard()
                self.dashboard.go_to_section("widgets")
                self.applet_stack.set_visible_child(self.nhistory)
                return

        dashboard_sections_map = {
            "agents": self.dashboard.agents,
            "pins": self.dashboard.pins,
            "kanban": self.dashboard.kanban,
            "wallpapers": self.dashboard.wallpapers,
            "mixer": self.dashboard.mixer,
        }
        if widget_name in dashboard_sections_map:
            section_widget_instance = dashboard_sections_map[widget_name]

            if (
                is_dashboard_currently_visible
                and self.dashboard.stack.get_visible_child() == section_widget_instance
            ):
                self.close_notch()
                return

        target_widget_on_stack = None
        action_on_open = None
        focus_action = None

        hide_bar_revealers = False

        widget_configs = {
            "tmux": {"instance": self.tmux, "action": self.tmux.open_manager},
            "cliphist": {
                "instance": self.cliphist,
                "action": lambda: GLib.idle_add(self.cliphist.open),
            },
            "launcher": {
                "instance": self.launcher,
                "action": self.launcher.open_launcher,
                "focus": lambda: (
                    self.launcher.search_entry.set_text(""),
                    self.launcher.search_entry.grab_focus(),
                ),
            },
            "emoji": {
                "instance": self.emoji,
                "action": self.emoji.open_picker,
                "focus": lambda: (
                    self.emoji.search_entry.set_text(""),
                    self.emoji.search_entry.grab_focus(),
                ),
            },
            "overview": {"instance": self.overview, "hide_revealers": True},
            "power": {"instance": self.power},
            "tools": {"instance": self.tools},
        }

        if widget_name in widget_configs:
            config = widget_configs[widget_name]
            target_widget_on_stack = config["instance"]
            action_on_open = config.get("action")
            focus_action = config.get("focus")
            hide_bar_revealers = config.get("hide_revealers", False)

            if current_stack_child == target_widget_on_stack:
                self.close_notch()
                return
        else:
            target_widget_on_stack = self.dashboard
            hide_bar_revealers = True

        self._capture_focus_return_target()
        self._claim_keyboard()
        self.stack.set_visible_child(target_widget_on_stack)

        if action_on_open:
            action_on_open()
        if focus_action:
            focus_action()

        if target_widget_on_stack == self.dashboard:
            if widget_name == "bluetooth":
                self.dashboard.go_to_section("widgets")
                self.applet_stack.set_visible_child(self.btdevices)
            elif widget_name == "network_applet":
                self.dashboard.go_to_section("widgets")
                self.applet_stack.set_visible_child(self.nwconnections)
            elif widget_name in dashboard_sections_map:
                self.dashboard.go_to_section(widget_name)
            elif widget_name == "dashboard":
                self.dashboard.go_to_section("widgets")
                self.applet_stack.set_visible_child(self.nhistory)

        if (
            data.BAR_POSITION in ["Top", "Bottom"]
            and data.PANEL_THEME == "Panel"
            or data.BAR_POSITION in ["Bottom"]
            and data.PANEL_THEME == "Notch"
        ):
            self.bar.revealer_right.set_reveal_child(True)
            self.bar.revealer_left.set_reveal_child(True)
        else:
            self.bar.revealer_right.set_reveal_child(not hide_bar_revealers)
            self.bar.revealer_left.set_reveal_child(not hide_bar_revealers)

        self._is_notch_open = True

    def _resume_compact_visualizer(self):
        self._visualizer_resume_timeout = None
        if not self._is_notch_open:
            self.player_small.set_visualizer_enabled(True)
        return False

    def toggle_hidden(self):
        self.hidden = not self.hidden
        self.set_visible(not self.hidden)

    def _on_compact_scroll(self, widget, event):
        if self._scrolling:
            return True

        children = self.compact_stack.get_children()
        current = children.index(self.compact_stack.get_visible_child())
        new_index = current

        if event.direction == Gdk.ScrollDirection.SMOOTH:
            if event.delta_y < -0.1:
                new_index = (current - 1) % len(children)
            elif event.delta_y > 0.1:
                new_index = (current + 1) % len(children)
            else:
                return False
        elif event.direction == Gdk.ScrollDirection.UP:
            new_index = (current - 1) % len(children)
        elif event.direction == Gdk.ScrollDirection.DOWN:
            new_index = (current + 1) % len(children)
        else:
            return False

        self.compact_stack.set_visible_child(children[new_index])
        self._scrolling = True
        GLib.timeout_add(250, self._reset_scrolling)
        return True

    def _reset_scrolling(self):
        self._scrolling = False
        return False

    def on_player_vanished(self, *args):
        if self.player_small.mpris_label.get_label() == "Nothing Playing":
            self.compact_stack.set_visible_child(self.active_window_box)

    def restore_label_properties(self):
        label = self.active_window_label
        if isinstance(label, Gtk.Label):
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_single_line_mode(True)
            label.set_max_width_chars(ACTIVE_TITLE_MAX_CHARS)
            label.set_hexpand(True)
            label.set_halign(Gtk.Align.FILL)
            label.queue_resize()

    def _build_app_identifiers_map(self):
        """Build a mapping of app identifiers (class names, executables, names) to DesktopApp objects"""
        identifiers = {}
        for app in self._all_apps:
            if app.name:
                identifiers[app.name.lower()] = app

            if app.display_name:
                identifiers[app.display_name.lower()] = app

            if app.window_class:
                identifiers[app.window_class.lower()] = app

            if app.executable:
                exe_basename = app.executable.split("/")[-1].lower()
                identifiers[exe_basename] = app

            if app.command_line:
                cmd_base = app.command_line.split()[0].split("/")[-1].lower()
                identifiers[cmd_base] = app

        return identifiers

    def find_app(self, app_id: str):
        """Find a DesktopApp object by various identifiers using the pre-built map."""
        normalized_id = app_id.lower()
        return self.app_identifiers.get(normalized_id)

    def update_window_icon(self, app_id):
        """Resolve and normalize an icon once per app class.

        DesktopApp caches its first loaded pixbuf regardless of the size later
        requested. Without an explicit scale here, an app first shown in a
        larger widget can make the compact notch grow beyond its 40px height.
        """
        if not app_id or app_id == "unknown":
            self.window_icon.set_visible(False)
            return

        self.window_icon.set_visible(True)
        normalized_id = app_id.casefold()
        if normalized_id not in self._window_icon_cache:
            icon_size = ACTIVE_WINDOW_ICON_SIZE
            desktop_app = self.find_app(app_id)
            icon_pixbuf = (
                desktop_app.get_icon_pixbuf(size=icon_size) if desktop_app else None
            )
            if not icon_pixbuf:
                icon_pixbuf = self.icon_resolver.get_icon_pixbuf(app_id, icon_size)
            if not icon_pixbuf and "-" in app_id:
                icon_pixbuf = self.icon_resolver.get_icon_pixbuf(
                    app_id.split("-")[0], icon_size
                )
            if icon_pixbuf:
                icon_pixbuf = icon_pixbuf.scale_simple(
                    ACTIVE_WINDOW_ICON_SIZE,
                    ACTIVE_WINDOW_ICON_SIZE,
                    GdkPixbuf.InterpType.BILINEAR,
                )
            self._window_icon_cache[normalized_id] = icon_pixbuf

        icon_pixbuf = self._window_icon_cache[normalized_id]
        if icon_pixbuf:
            self.window_icon.set_from_pixbuf(icon_pixbuf)
        else:
            self.window_icon.set_from_icon_name(
                "application-x-executable-symbolic", ACTIVE_WINDOW_ICON_SIZE
            )

    def _on_active_window_event(self, _connection, event):
        if not event.data:
            self._schedule_active_window_reconcile()
            return
        window_class = (event.data[0] or "").strip()
        if not window_class or window_class.casefold() == "unknown":
            # Releasing an exclusive layer-shell keyboard grab emits a brief
            # empty activewindow event even though the original client remains
            # focused. Keep the last valid compact state until Hyprland settles.
            self._schedule_active_window_reconcile()
            return
        window_title = event.data[1] if len(event.data) > 1 else window_class
        class_changed = self.on_active_window_changed(window_class)
        display_text = self._active_window_display_text(window_class, window_title)
        self._queue_active_title(display_text, immediate=class_changed)

    def _schedule_active_window_reconcile(self):
        """Refresh the real client after transient layer-shell focus events."""
        if self._active_window_reconcile_timeout is not None:
            GLib.source_remove(self._active_window_reconcile_timeout)
        self._active_window_reconcile_timeout = GLib.timeout_add(
            80, self._reconcile_active_window
        )

    def _reconcile_active_window(self):
        self._active_window_reconcile_timeout = None
        self._initialize_active_window()
        return False

    def _active_window_display_text(self, window_class, window_title):
        """Use the application name for ArchFlow and the title elsewhere."""
        if not self._compact_uses_app_name:
            return window_title
        desktop_app = self.find_app(window_class) if window_class else None
        if desktop_app:
            return desktop_app.display_name or desktop_app.name or window_class
        fallback = (window_class or "Desktop").rsplit(".", 1)[-1]
        return fallback.replace("-", " ").replace("_", " ").title()

    def _clean_active_title(self, title):
        title = (title or "").strip()
        title = title.lstrip(ACTIVE_TITLE_SPINNERS).lstrip()
        return "Desktop" if not title or title == "unknown" else title

    def _queue_active_title(self, title, immediate=False):
        cleaned_title = self._clean_active_title(title)
        if cleaned_title == self._active_title:
            return
        self._pending_active_title = cleaned_title

        if getattr(self, "_is_notch_open", False) and not immediate:
            return
        if self._active_title_timeout is not None:
            GLib.source_remove(self._active_title_timeout)
            self._active_title_timeout = None
        if immediate:
            self._flush_active_title()
        else:
            self._active_title_timeout = GLib.timeout_add(
                250, self._flush_active_title
            )

    def _flush_active_title(self):
        self._active_title_timeout = None
        if self._pending_active_title != self._active_title:
            self._active_title = self._pending_active_title
            # Updating the button label would replace its Gtk.Label and lose
            # ellipsization/max-width properties. Keep one capped label alive.
            self.active_window_label.set_text(self._active_title)
            self.active_window.set_tooltip_text(self._active_title)
        return False

    def _queue_occlusion_refresh(self, *_):
        if self._occlusion_refresh_id is None:
            self._occlusion_refresh_id = GLib.timeout_add(50, self._check_occlusion)

    def _check_occlusion(self):
        """
        Check if top 40px of the screen is occluded by any window
        and update the notch_revealer accordingly.
        """

        occlusion_edge = "top"
        occlusion_size = 40

        self._occlusion_refresh_id = None
        if self.is_hovered or self._is_notch_open or self._prevent_occlusion:
            return False

        try:
            workspace = json.loads(
                self._hyprland_connection.send_command("j/activeworkspace").reply.decode()
            )["id"]
            monitors = json.loads(
                self._hyprland_connection.send_command("j/monitors").reply.decode()
            )
            clients = json.loads(
                self._hyprland_connection.send_command("j/clients").reply.decode()
            )
            is_occluded = check_occlusion(
                (occlusion_edge, occlusion_size), clients, monitors, workspace
            )
            self.notch_revealer.set_reveal_child(not is_occluded)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            self.notch_revealer.set_reveal_child(True)

        return False

    def _initialize_active_window(self):
        """Perform the single startup query needed before events take over."""
        try:
            reply = self._hyprland_connection.send_command("j/activewindow").reply
            active_window_data = json.loads(reply.decode())
            window_class = active_window_data.get(
                "initialClass", ""
            ) or active_window_data.get("class", "")
            window_title = active_window_data.get("title", window_class)
            self.on_active_window_changed(window_class, reveal=False)
            self._queue_active_title(
                self._active_window_display_text(window_class, window_title),
                immediate=True,
            )
        except Exception as e:
            print(f"Error initializing active window: {e}")
        return False

    def on_active_window_changed(self, new_window_class, reveal=True):
        """
        Temporarily remove the 'occluded' class when active window class changes
        to make the notch visible momentarily.
        """

        if new_window_class != self._current_window_class:
            self._current_window_class = new_window_class
            self.update_window_icon(new_window_class)

            if data.PANEL_THEME != "Notch" or not reveal:
                return True

            if self._occlusion_timer_id is not None:
                GLib.source_remove(self._occlusion_timer_id)
                self._occlusion_timer_id = None

            self._prevent_occlusion = True
            self.notch_revealer.set_reveal_child(True)

            self._occlusion_timer_id = GLib.timeout_add(
                500, self._restore_occlusion_check
            )
            return True
        return False

    def _restore_occlusion_check(self):
        """Re-enable occlusion checking after temporary visibility"""

        self._prevent_occlusion = False
        self._occlusion_timer_id = None

        return False

    def open_launcher_with_text(self, initial_text):
        """Open the launcher with initial text in the search field."""

        self._launcher_transitioning = True

        if initial_text:
            self._typed_chars_buffer = initial_text

        if self.stack.get_visible_child() == self.launcher:
            current_text = self.launcher.search_entry.get_text()
            self.launcher.search_entry.set_text(current_text + initial_text)

            self.launcher.search_entry.set_position(-1)
            self.launcher.search_entry.select_region(-1, -1)
            self.launcher.search_entry.grab_focus()
            return

        self._claim_keyboard()

        for style in [
            "launcher",
            "dashboard",
            "notification",
            "overview",
            "emoji",
            "power",
            "tools",
            "tmux",
        ]:
            self.stack.remove_style_class(style)
        for w in [
            self.launcher,
            self.dashboard,
            self.overview,
            self.emoji,
            self.power,
            self.tools,
            self.tmux,
            self.cliphist,
        ]:
            w.remove_style_class("open")

        self.stack.add_style_class("launcher")
        self.stack.set_visible_child(self.launcher)
        self.launcher.add_style_class("open")

        self.launcher.ensure_initialized()

        self.launcher.open_launcher()

        if self._launcher_transition_timeout:
            GLib.source_remove(self._launcher_transition_timeout)

        self._launcher_transition_timeout = GLib.timeout_add(
            150, self._finalize_launcher_transition
        )

        self.bar.revealer_right.set_reveal_child(True)
        self.bar.revealer_left.set_reveal_child(True)

        self._is_notch_open = True

    def _finalize_launcher_transition(self):
        """Apply buffered text and finalize launcher transition"""

        if self._typed_chars_buffer:
            entry = self.launcher.search_entry
            entry.set_text(self._typed_chars_buffer)

            entry.grab_focus()

            GLib.timeout_add(10, self._ensure_no_text_selection)
            GLib.timeout_add(50, self._ensure_no_text_selection)
            GLib.timeout_add(100, self._ensure_no_text_selection)

            print(f"Applied buffered text: '{self._typed_chars_buffer}'")

            self._typed_chars_buffer = ""

        self._launcher_transitioning = False
        self._launcher_transition_timeout = None

        return False

    def _ensure_no_text_selection(self):
        """Make absolutely sure no text is selected in the search entry"""
        entry = self.launcher.search_entry

        text_len = len(entry.get_text())

        entry.set_position(text_len)

        entry.select_region(text_len, text_len)

        if not entry.has_focus():
            entry.grab_focus()

            GLib.idle_add(lambda: entry.select_region(text_len, text_len))

        return False

    def on_key_press(self, widget, event):
        """Handle key presses at the notch level"""

        if self._launcher_transitioning:
            keyval = event.keyval
            keychar = chr(keyval) if 32 <= keyval <= 126 else None

            is_valid_char = (
                (keyval >= Gdk.KEY_a and keyval <= Gdk.KEY_z)
                or (keyval >= Gdk.KEY_A and keyval <= Gdk.KEY_Z)
                or (keyval >= Gdk.KEY_0 and keyval <= Gdk.KEY_9)
                or keyval
                in (Gdk.KEY_space, Gdk.KEY_underscore, Gdk.KEY_minus, Gdk.KEY_period)
            )

            if is_valid_char and keychar:
                self._typed_chars_buffer += keychar
                print(
                    f"Buffered character: {keychar}, buffer now: '{self._typed_chars_buffer}'"
                )
                return True

        if (
            self.stack.get_visible_child() == self.dashboard
            and self.dashboard.stack.get_visible_child() == self.dashboard.widgets
        ):
            if self.stack.get_visible_child() == self.launcher:
                return False

            keyval = event.keyval
            keychar = chr(keyval) if 32 <= keyval <= 126 else None

            is_valid_char = (
                (keyval >= Gdk.KEY_a and keyval <= Gdk.KEY_z)
                or (keyval >= Gdk.KEY_A and keyval <= Gdk.KEY_Z)
                or (keyval >= Gdk.KEY_0 and keyval <= Gdk.KEY_9)
                or keyval
                in (Gdk.KEY_space, Gdk.KEY_underscore, Gdk.KEY_minus, Gdk.KEY_period)
            )

            if is_valid_char and keychar:
                print(f"Notch received keypress: {keychar}")

                self.open_launcher_with_text(keychar)
                return True

        return False
