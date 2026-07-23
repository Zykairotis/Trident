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
    assert paste_code.index("sendshortcut") < paste_code.index("wtype_command")
    assert paste_code.index("wtype_command") < paste_code.index("ydotool_command")
    assert "keycode:47" in paste_code
    assert 'response == "ok"' in paste_code


def test_fixed_focus_delays_removed():
    assert "GLib.timeout_add(500" not in CLIPHIST
    assert "GLib.timeout_add(80, _do_paste" not in CLIPHIST
    assert '["hyprctl", "activewindow", "-j"]' not in CLIPHIST
