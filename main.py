import os
import subprocess
import setproctitle
from fabric import Application
from fabric.utils import exec_shell_command_async, get_relative_path
import gi
from loguru import logger

gi.require_version("GLib", "2.0")
from gi.repository import GLib
from config.data import (
    APP_NAME,
    APP_NAME_CAP,
    CACHE_DIR,
    CONFIG_FILE,
    HOME_DIR,
    UPDATER,
    DESKTOP_WIDGETS,
    DEBUG_UI,
)


from modules.bar import Bar
from modules.corners import Corners
from modules.dock import Dock
from modules.notch import Notch
from modules.deskwidgets import Deskwidgets
from modules.notifications import NotificationPopup
from modules.updater import check_for_updates
from services.agent_deck import AgentDeckService
from utils.benchmark_probe import BenchmarkProbe
from utils.ui_debug import UiDebug


def prioritize_ui_scope():
    """Give short GTK frame bursts priority over CPU-heavy terminal jobs."""
    try:
        with open("/proc/self/cgroup") as cgroup_file:
            scope = cgroup_file.read().strip().rsplit("/", 1)[-1]
        if scope.endswith(".scope"):
            subprocess.run(
                [
                    "systemctl",
                    "--user",
                    "set-property",
                    scope,
                    "CPUWeight=1000",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2,
                check=False,
            )
    except (OSError, subprocess.SubprocessError):
        pass

fonts_updated_file = f"{CACHE_DIR}/fonts_updated"
hyprconf = get_relative_path("config.json")

for log in [
    "fabric.hyprland.widgets",
    "fabric.audio.service",
    "fabric.core.widgets.wm",
    "fabric.bluetooth.service",
    "services.network",
    "widgets.wayland",
    "modules.cavalcade",
    "modules.notifications",
    "modules.overview",
]:
    logger.disable(log)


if __name__ == "__main__":
    setproctitle.setproctitle(APP_NAME)
    prioritize_ui_scope()

    if not os.path.isfile(CONFIG_FILE):
        config_script_path = get_relative_path("config/config.py")
        exec_shell_command_async(f"python {config_script_path}")

    current_wallpaper = os.path.expanduser("~/.current.wall")
    if not os.path.exists(current_wallpaper):
        example_wallpaper = os.path.expanduser(
            f"~/.config/{APP_NAME}/assets/wallpapers_example/example-1.jpg"
        )
        os.symlink(example_wallpaper, current_wallpaper)

    # Load configuration
    from config.data import load_config

    config = load_config()

    if UPDATER:
        GLib.idle_add(check_for_updates)
        # Every hour
        GLib.timeout_add(3600000, lambda: (check_for_updates(), True)[1])

    corners = Corners()
    agent_deck = AgentDeckService() if config.get("agent_deck_enabled", True) else None
    bar = Bar(agent_deck=agent_deck)
    notch = Notch(agent_deck=agent_deck)
    dock = Dock()
    bar.notch = notch
    notch.bar = bar
    notification = NotificationPopup(
        widgets=notch.dashboard.widgets,
        agent_deck=agent_deck,
        notch=notch,
    )
    widgets = Deskwidgets()
    # Set corners visibility based on config

    widgetsvisible = DESKTOP_WIDGETS
    widgets.set_visible(widgetsvisible)

    # Set corners visibility based on config
    corners_visible = config.get("corners_visible", True)
    corners.set_visible(corners_visible)

    application_windows = [bar, notch, dock, notification, corners, widgets]
    if agent_deck and hasattr(bar.agent_session_lane, "dropdown"):
        application_windows.append(bar.agent_session_lane.dropdown)
    app = Application(f"{APP_NAME}", *application_windows)

    ui_debug = UiDebug(enabled=DEBUG_UI).install(
        app, application_windows
    )
    notch.ui_debug = ui_debug

    if agent_deck:
        agent_deck.start()

    def set_css():
        app.set_stylesheet_from_file(
            get_relative_path("main.css"),
        )

    app.set_css = set_css
    benchmark_probe = BenchmarkProbe(notch=notch, bar=bar, app=app)

    app.set_css()
    app.run()
