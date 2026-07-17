import gi

gi.require_version("Gray", "0.1")
from gi.repository import Gray, Gtk, Gdk, GdkPixbuf, Gio, GLib

from loguru import logger
import config.data as data
import modules.icons as icons


WATCHER_BUS_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_BUS_PATH = "/StatusNotifierWatcher"
WATCHER_INTERFACE = "org.kde.StatusNotifierWatcher"


class SystemTray(Gtk.Box):
    def __init__(self, pixel_size: int = 20, **kwargs) -> None:
        orientation = (
            Gtk.Orientation.HORIZONTAL
            if not data.VERTICAL
            else Gtk.Orientation.VERTICAL
        )
        super().__init__(name="systray", orientation=orientation, spacing=2, **kwargs)
        self.pixel_size = pixel_size
        self._enabled = True
        self._expanded = False
        self._items = {}
        self._pending_items = {}

        self.items_box = Gtk.Box(orientation=orientation, spacing=8)
        self.revealer = Gtk.Revealer()
        self.revealer.set_transition_type(
            Gtk.RevealerTransitionType.SLIDE_LEFT
            if not data.VERTICAL
            else Gtk.RevealerTransitionType.SLIDE_UP
        )
        self.revealer.set_transition_duration(180)
        self.revealer.add(self.items_box)

        self.toggle_label = Gtk.Label(name="systray-toggle-label")
        self.toggle_button = Gtk.Button(name="systray-toggle")
        self.toggle_button.set_relief(Gtk.ReliefStyle.NONE)
        self.toggle_button.add(self.toggle_label)
        self.toggle_button.connect("clicked", self.toggle_drawer)

        self.pack_start(self.toggle_button, False, False, 0)
        self.pack_start(self.revealer, False, False, 0)
        self.toggle_button.show_all()
        self.items_box.show()
        self.revealer.show()
        self._set_expanded(False)

        # Gray implements a StatusNotifierWatcher itself.  When another desktop
        # service (commonly KDE's kded6) already owns the watcher name, creating
        # a second watcher silently leaves the tray empty.  In that case Trident
        # acts as a host for the existing watcher and builds Gray.Items from it.
        if self._watcher_has_owner():
            self.watcher = None
            self._connect_to_existing_watcher()
        else:
            self.watcher = Gray.Watcher()
            self.watcher.connect("item-added", self.on_item_added)

        self._update_visibility()

    def set_visible(self, visible):
        """Track the configured visibility independently from tray contents."""
        self._enabled = bool(visible)
        self._update_visibility()

    def _update_visibility(self):
        count = len(self._items)
        super().set_visible(self._enabled and count > 0)
        self.toggle_button.set_tooltip_text(
            f"Background apps ({count})" if count else "No background apps"
        )

    @staticmethod
    def _watcher_has_owner():
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            result = bus.call_sync(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "NameHasOwner",
                GLib.Variant("(s)", (WATCHER_BUS_NAME,)),
                GLib.VariantType.new("(b)"),
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
            return bool(result.unpack()[0])
        except GLib.Error as error:
            logger.warning(f"Could not check for an existing system tray: {error}")
            return False

    def _connect_to_existing_watcher(self):
        try:
            self.watcher_proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION,
                Gio.DBusProxyFlags.NONE,
                None,
                WATCHER_BUS_NAME,
                WATCHER_BUS_PATH,
                WATCHER_INTERFACE,
                None,
            )
            self.watcher_proxy.connect("g-signal", self._on_watcher_signal)
            registered = self.watcher_proxy.get_cached_property(
                "RegisteredStatusNotifierItems"
            )
            for identifier in registered.unpack() if registered else []:
                self._add_remote_item(identifier)
        except GLib.Error as error:
            logger.error(f"Could not connect to the existing system tray: {error}")

    def _on_watcher_signal(self, _proxy, _sender, signal_name, parameters):
        if signal_name == "StatusNotifierItemRegistered":
            self._add_remote_item(parameters.unpack()[0])
        elif signal_name == "StatusNotifierItemUnregistered":
            self._remove_item(parameters.unpack()[0])

    @staticmethod
    def _split_identifier(identifier):
        slash = identifier.find("/")
        if slash == -1:
            return identifier, "/StatusNotifierItem"
        return identifier[:slash], identifier[slash:]

    def _add_remote_item(self, identifier):
        if identifier in self._items or identifier in self._pending_items:
            return
        bus_name, bus_path = self._split_identifier(identifier)
        if not bus_name:
            logger.warning(f"Ignoring invalid tray item identifier: {identifier}")
            return

        item = Gray.Item.new(bus_name, bus_path)
        self._pending_items[identifier] = item
        item.connect(
            "ready",
            lambda ready_item: self._on_remote_item_ready(identifier, ready_item),
        )
        item.connect("error", lambda *_: self._pending_items.pop(identifier, None))
        item.connect("removed", lambda *_: self._remove_item(identifier))

    def _on_remote_item_ready(self, identifier, item):
        if self._pending_items.pop(identifier, None) is None:
            return
        self._add_item(identifier, item)

    def toggle_drawer(self, *_):
        self._set_expanded(not self._expanded)

    def _set_expanded(self, expanded):
        self._expanded = expanded
        self.revealer.set_reveal_child(expanded)
        if data.VERTICAL:
            markup = icons.chevron_up if expanded else icons.chevron_down
        else:
            markup = icons.chevron_right if expanded else icons.chevron_left
        self.toggle_label.set_markup(markup)

    def _add_item(self, identifier, item):
        if identifier in self._items:
            return
        item_button = self.do_bake_item_button(item)
        self._items[identifier] = (item, item_button)
        item.connect("removed", lambda *_: self._remove_item(identifier))
        self.items_box.pack_start(item_button, False, False, 0)
        item_button.show_all()
        self._update_visibility()

    def _remove_item(self, identifier):
        self._pending_items.pop(identifier, None)
        entry = self._items.pop(identifier, None)
        if entry:
            entry[1].destroy()
        if not self._items:
            self._set_expanded(False)
        self._update_visibility()

    def on_item_added(self, _, identifier: str):
        item = self.watcher.get_item_for_identifier(identifier)
        if item is not None:
            self._add_item(identifier, item)

    def do_bake_item_button(self, item: Gray.Item) -> Gtk.Button:
        button = Gtk.Button()
        self._set_item_tooltip(button, item)
        item.connect("changed", lambda *_: self._set_item_tooltip(button, item))

        button.connect(
            "button-press-event",
            lambda button, event: self.on_button_click(button, item, event),
        )
        pixmap = Gray.get_pixmap_for_pixmaps(item.get_icon_pixmaps(), self.pixel_size)

        try:
            if pixmap is not None:
                pixbuf = pixmap.as_pixbuf(self.pixel_size, GdkPixbuf.InterpType.HYPER)
            else:
                icon_name = item.get_icon_name()
                icon_theme_path = item.get_icon_theme_path()

                # Use custom theme path if available
                if icon_theme_path:
                    custom_theme = Gtk.IconTheme.new()
                    custom_theme.prepend_search_path(icon_theme_path)
                    try:
                        pixbuf = custom_theme.load_icon(
                            icon_name,
                            self.pixel_size,
                            Gtk.IconLookupFlags.FORCE_SIZE,
                        )
                    except GLib.Error:
                        # Fallback to default theme if custom path fails
                        pixbuf = Gtk.IconTheme.get_default().load_icon(
                            icon_name,
                            self.pixel_size,
                            Gtk.IconLookupFlags.FORCE_SIZE,
                        )
                else:
                    try:
                        # Load icon from default theme
                        pixbuf = Gtk.IconTheme.get_default().load_icon(
                            icon_name,
                            self.pixel_size,
                            Gtk.IconLookupFlags.FORCE_SIZE,
                        )
                    except Exception as e:
                        logger.warning(f"Failed to load icon from default theme {e}")
                        pixbuf = Gtk.IconTheme.get_default().load_icon(
                            "image-missing",
                            self.pixel_size,
                            Gtk.IconLookupFlags.FORCE_SIZE,
                        )
        except GLib.Error:
            # Fallback to 'image-missing' icon
            pixbuf = Gtk.IconTheme.get_default().load_icon(
                "image-missing",
                self.pixel_size,
                Gtk.IconLookupFlags.FORCE_SIZE,
            )

        button.set_image(Gtk.Image.new_from_pixbuf(pixbuf))
        return button

    @staticmethod
    def _set_item_tooltip(button, item):
        button.set_tooltip_text(SystemTray._item_name(item))

    @staticmethod
    def _item_name(item):
        name = (item.get_title() or item.get_id() or "Background app").strip()
        name = name.split("_status_icon", 1)[0].replace("_", " ")
        return name[:1].upper() + name[1:]

    def on_button_click(self, button, item: Gray.Item, event):
        if event.button == Gdk.BUTTON_PRIMARY:  # Left click
            try:
                item.activate(event.x, event.y)
            except Exception as e:
                print(f"Error activating item: {e}")
        elif event.button == Gdk.BUTTON_SECONDARY:  # Right click
            menu = item.get_menu()
            if menu:
                menu.set_name("system-tray-menu")
                if data.GLASS_ENABLED:
                    # Gtk.Menu may be a separate popup toplevel, so it cannot
                    # rely on ancestry from the Bar's glass-enabled class.
                    menu.get_style_context().add_class("glass-popup")
                menu.popup_at_widget(
                    button,
                    Gdk.Gravity.SOUTH,
                    Gdk.Gravity.NORTH,
                    event,
                )
            else:
                item.context_menu(event.x, event.y)
