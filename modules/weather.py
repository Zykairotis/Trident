import gi
import urllib.parse
import requests
from gi.repository import GLib

from fabric.widgets.label import Label
from fabric.widgets.button import Button

gi.require_version("Gtk", "3.0")
import modules.icons as icons
import config.data as data
from config.data import load_config

config = load_config()


class Weather(Button):
    def __init__(self, **kwargs) -> None:
        super().__init__(name="weather", orientation="h", spacing=8, **kwargs)
        self.label = Label(name="weather-label", markup=icons.loader)
        self.add(self.label)
        self.enabled = config.get(
            "bar_weather_visible", False
        )  # Add a flag to track if the component should be shown
        self.session = requests.Session()  # Reuse HTTP connection
        self._fetch_in_flight = False
        self._fetch_generation = 0
        self._destroyed = False
        # Update every 10 minutes
        self._weather_timer_id = GLib.timeout_add_seconds(600, self.fetch_weather)
        self.connect("destroy", self._on_destroy)
        self.fetch_weather()

    def get_location(self):
        """Fetch user's city using IP geolocation."""
        try:
            response = self.session.get(
                "https://ipinfo.io/json", timeout=5, stream=True
            )
            if response.ok:
                return response.json().get("city", "")
        except requests.RequestException:
            pass
        return ""

    def set_visible(self, visible):
        """Override to track external visibility setting"""
        # Only update actual visibility if weather data is available
        if (
            visible
            and hasattr(self, "has_weather_data")
            and self.has_weather_data
            and self.enabled
        ):
            super().set_visible(self.enabled)
        else:
            super().set_visible(False)

    def fetch_weather(self):
        if self._fetch_in_flight or self._destroyed:
            return True
        self._fetch_in_flight = True
        self._fetch_generation += 1
        generation = self._fetch_generation
        GLib.Thread.new("weather-fetch", self._fetch_weather_thread, generation)
        return True

    def _fetch_weather_thread(self, generation):
        # Let wttr.in determine location based on IP
        location = self.get_location()
        locsafe = urllib.parse.quote(location)
        if not location:
            return GLib.idle_add(self._update_ui, generation, None, None)
        url = (
            f"https://wttr.in/{locsafe}?format=%c+%t"
            if not data.VERTICAL
            else f"https://wttr.in/{locsafe}?format=%c"
        )
        # Get detailed info for tooltip
        tooltip_url = (
            f"https://wttr.in/{locsafe}?format=%l:+%C,+%t+(%f),+Humidity:+%h,+Wind:+%w"
        )

        try:
            response = self.session.get(url, timeout=5)
            if response.ok:
                weather_data = response.text.strip()
                if "Unknown" in weather_data:
                    self.has_weather_data = False
                    GLib.idle_add(self._update_ui, generation, None, None)
                else:
                    # Get tooltip data
                    tooltip_response = self.session.get(tooltip_url, timeout=5)
                    tooltip_text = tooltip_response.text.strip() if tooltip_response.ok else ""
                    GLib.idle_add(
                        self._update_ui,
                        generation,
                        weather_data.replace(" ", ""),
                        tooltip_text,
                    )
            else:
                GLib.idle_add(self._update_ui, generation, None, None)
        except Exception as e:
            print(f"Error fetching weather: {e}")
            GLib.idle_add(self._update_ui, generation, None, None)

    def _update_ui(self, generation, text, tooltip):
        if self._destroyed or generation != self._fetch_generation:
            return False
        self._fetch_in_flight = False
        self.has_weather_data = bool(text)
        if text:
            self.label.set_label(text)
            if tooltip:
                self.set_tooltip_text(tooltip)
            self.set_visible(True)
        else:
            self.label.set_markup(f"{icons.cloud_off} Unavailable")
            super().set_visible(False)
        return False

    def _on_destroy(self, *_):
        self._destroyed = True
        self._fetch_generation += 1
        if self._weather_timer_id:
            GLib.source_remove(self._weather_timer_id)
            self._weather_timer_id = None
        self.session.close()
