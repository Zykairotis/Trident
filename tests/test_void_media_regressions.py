from pathlib import Path


ROOT = Path(__file__).parents[1]


def test_void_keeps_widgets_internal_id():
    source = (ROOT / "modules/dashboard.py").read_text()
    assert 'add_titled(self.widgets, "widgets", "Void")' in source


def test_notification_history_pages_five_rows():
    source = (ROOT / "modules/notifications.py").read_text()
    assert "PAGE_SIZE = 5" in source
    assert 'connect("edge-reached", self._on_edge_reached)' in source


def test_artwork_decode_and_download_are_bounded():
    circle_image = (ROOT / "widgets/circle_image.py").read_text()
    player = (ROOT / "modules/player.py").read_text()
    assert "new_from_file_at_scale" in circle_image
    assert "MAX_ARTWORK_BYTES = 8 * 1024 * 1024" in player
    assert "response.read(MAX_ARTWORK_BYTES + 1)" in player


def test_media_manager_is_shared_and_browser_enabled():
    player = (ROOT / "modules/player.py").read_text()
    settings = (ROOT / "config/settings_constants.py").read_text()
    assert player.count("get_default_mpris_manager()") == 2
    assert '"media_include_browsers": True' in settings


def test_browser_player_instances_are_recognized():
    source = (ROOT / "modules/player.py").read_text()
    assert '"brave" in pn' in source
    assert 'pn.startswith("zen")' in source
    assert '"firefox" in pn' in source
    assert '"chromium" in pn' in source
