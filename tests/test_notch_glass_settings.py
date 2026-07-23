import ast
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_glass_off_explicitly_disables_every_trident_layer_blur():
    source = (ROOT / "config/settings_utils.py").read_text()
    assert 'glass_properties = """    blur = off' in source
    assert "    blur_popups = off" in source
    assert source.count("{glass_properties}") == 4


def test_every_active_window_style_has_css_and_preview():
    gui_tree = ast.parse((ROOT / "config/settings_gui.py").read_text())
    options_node = next(
        node.value
        for node in gui_tree.body
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name)
            and target.id == "ACTIVE_WINDOW_STYLE_OPTIONS"
            for target in node.targets
        )
    )
    options = ast.literal_eval(options_node)
    notch_css = (ROOT / "styles/notch.css").read_text()
    assert len(options) == 7
    for style, _label, _description in options:
        slug = style.casefold().replace(" ", "-")
        assert f"active-window-style-{slug}" in notch_css
        assert (ROOT / "assets/active-window-styles" / f"{slug}.svg").is_file()


def test_archflow_is_opaque_without_glass_and_translucent_when_enabled():
    notch_css = (ROOT / "styles/notch.css").read_text()
    glass_css = (ROOT / "styles/glass.css").read_text()

    assert "background-color: var(--glass-compact-bg);" not in notch_css
    assert ".glass-enabled #active-window-icon-pill" in glass_css
    assert "background-color: var(--glass-compact-bg);" in glass_css


def test_agent_session_strip_setting_is_persisted_and_applied():
    defaults = (ROOT / "config/settings_constants.py").read_text()
    gui = (ROOT / "config/settings_gui.py").read_text()
    main = (ROOT / "main.py").read_text()

    assert '"agent_deck_enabled": True' in defaults
    assert 'bind_vars.get("agent_deck_enabled", True)' in gui
    assert 'current_bind_vars_snapshot["agent_deck_enabled"]' in gui
    assert 'config.get("agent_deck_enabled", True)' in main
