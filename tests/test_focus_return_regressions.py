from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NOTCH = (ROOT / "modules/notch.py").read_text()
CLIPHIST = (ROOT / "modules/cliphist.py").read_text()


def test_focus_is_captured_before_keyboard_claim():
    open_path = NOTCH[NOTCH.index("def open_notch"):]
    assert open_path.index("self._capture_focus_return_target()") < open_path.index(
        "self._claim_keyboard()"
    )


def test_notch_uses_hyprland_connection_for_focus_return():
    focus_code = NOTCH[
        NOTCH.index("def _capture_focus_return_target"):
        NOTCH.index("def open_notch")
    ]
    assert 'send_command("j/activewindow")' in focus_code
    assert 'f"/dispatch focuswindow address:{target.address}"' in focus_code
    assert "subprocess" not in focus_code


def test_clipboard_decode_and_copy_run_in_worker():
    paste_code = CLIPHIST[
        CLIPHIST.index("def paste_item"):
        CLIPHIST.index("def delete_item")
    ]
    assert 'Thread(target=paste, daemon=True).start()' in paste_code
    assert 'GLib.idle_add(paste)' not in paste_code


def test_clipboard_has_one_enter_activation_path():
    assert "on_activate=" not in CLIPHIST
    assert "on_search_entry_key_press" in CLIPHIST


def test_paste_fallback_order():
    paste_code = CLIPHIST[
        CLIPHIST.index("def _send_paste_shortcut"):
        CLIPHIST.index("def delete_item")
    ]
    # Runtime order: delayed inject → (GUI) sendshortcut → wtype → ydotool.
    assert "_on_inject_delay" in paste_code
    assert paste_code.index("_try_sendshortcut") < paste_code.index(
        "_do_key_injection"
    )
    assert paste_code.index("wtype_command") < paste_code.index("ydotool_command")
    # Terminals must never short-circuit on sendshortcut (false "ok").
    assert "if terminal_target or target.xwayland" in paste_code
    assert 'response == "ok"' in paste_code
    # Terminals must use Ctrl+Shift+V, not plain Ctrl+V.
    assert "CTRL SHIFT" in paste_code
    assert "TERMINAL_PASTE_INJECT_DELAY_MS" in CLIPHIST
    # GUI sendshortcut uses key name, not flaky keycode form.
    assert ",v,address:" in paste_code


def test_terminal_class_matching_covers_scratchpads():
    assert "wezterm-scratchpad" in CLIPHIST
    assert "def _is_terminal_class" in CLIPHIST
    assert "TERMINAL_CLASS_FRAGMENTS" in CLIPHIST


def test_clipboard_settle_before_paste():
    paste_code = CLIPHIST[
        CLIPHIST.index("def paste_item"):
        CLIPHIST.index("def delete_item")
    ]
    assert "_copy_decoded_to_clipboard" in paste_code
    assert "wl-paste" in CLIPHIST


def test_shift_enter_prefers_keyboard_selection():
    key_code = CLIPHIST[
        CLIPHIST.index("def on_search_entry_key_press"):
        CLIPHIST.index("def _get_hovered_item_id")
    ]
    assert "self.selected_index != -1" in key_code
    assert key_code.index("self.selected_index != -1") < key_code.index(
        "_get_hovered_item_id"
    )


def test_fixed_focus_delays_removed():
    assert "GLib.timeout_add(500" not in CLIPHIST
    assert "GLib.timeout_add(80, _do_paste" not in CLIPHIST
    assert '["hyprctl", "activewindow", "-j"]' not in CLIPHIST
