#!/usr/bin/env python3
"""Small runnable check for persistent Agent Deck strip lifecycle."""

import os
import sys
import tempfile
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp(prefix="trident-agent-bar-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules.agent_session_bar import AgentSessionBar
from services.agent_deck import AgentDeckService, AgentSession
import config.data as data


def flush_events():
    while Gtk.events_pending():
        Gtk.main_iteration_do(False)


service = AgentDeckService(3)
service.sessions = {
    "one": AgentSession(
        id="one",
        title="Trident",
        status="running",
        path="/tmp/trident",
        tool="codex",
    ),
    "two": AgentSession(
        id="two",
        title="Trading-Z",
        status="error",
        path="/tmp/trading-z",
        tool="codex",
    ),
}
bar = AgentSessionBar(service)
bar.show_all()

assert bar.get_visible() and bar.icon_button.get_visible()
assert bar.strip_events.get_visible()
assert bar.get_size_request()[0] == 256
assert bar.icon_image.get_storage_type() == Gtk.ImageType.PIXBUF
assert "trident" in bar.session_label.get_text().casefold()
assert bar.running_count.get_text() == "1"
assert bar.done_count.get_text() == "1"

bar._select_session(1)
assert "trading-z" in bar.session_label.get_text().casefold()
assert bar.icon_image.get_storage_type() == Gtk.ImageType.PIXBUF
assert bar.running_count.get_text() == "1"
assert bar.done_count.get_text() == "1"
assert bar._selected_session_name() == "Trading-Z"

bar._build_popover()
header = bar.popover_box.get_children()[0]
assert header.get_children()[0].get_text() == "Agent Deck · Trading-Z"

bar._select_session(1)
assert "trident" in bar.session_label.get_text().casefold()

for style, orientation, child_count in (
    ("horizontal", Gtk.Orientation.HORIZONTAL, 3),
    ("pills", Gtk.Orientation.HORIZONTAL, 3),
    ("attention", Gtk.Orientation.HORIZONTAL, 1),
    ("vertical", Gtk.Orientation.VERTICAL, 3),
):
    data.AGENT_DECK_COUNTER_STYLE = style
    variant = AgentSessionBar(service)
    variant.show_all()
    assert variant.counter_style == style
    assert variant.counters.get_orientation() == orientation
    assert len(variant.counters.get_children()) == child_count
    if style == "attention":
        assert variant.attention_count.get_text() == "1"
        assert variant.attention_count.get_style_context().has_class("has-error")
    variant.dropdown.destroy()

data.AGENT_DECK_COUNTER_STYLE = "horizontal"

mixed_service = AgentDeckService(3)
mixed_service.sessions = {
    "codex": AgentSession(
        id="codex",
        title="Codex",
        status="waiting",
        path="/tmp/app",
        group="client-a",
        profile="default",
        tool="codex",
    ),
    "claude": AgentSession(
        id="claude",
        title="Claude",
        status="running",
        path="/tmp/app-worktree",
        parent_project_path="/tmp/app",
        group="client-a",
        profile="default",
        tool="claude-code",
    ),
    "pi": AgentSession(
        id="pi",
        title="Pi",
        status="running",
        path="/tmp/app",
        group="client-b",
        profile="default",
        tool="pi",
    ),
}
mixed = AgentSessionBar(mixed_service)
mixed.show_all()
assert len(mixed._sessions()) == 3
assert mixed.selected_tool == "codex"
assert "codex" in mixed.session_label.get_text().casefold()
mixed._select_session(1)
assert mixed.selected_tool == "claude"
mixed._select_session(1)
assert mixed.selected_tool == "pi"
mixed.dropdown.destroy()

# Same paths, worktrees, and forks remain separate Agent Deck sessions.
assert [session.id for session in mixed._sessions()] == ["codex", "claude", "pi"]
mixed._select_session(1)
assert mixed.selected_session_id == "codex"

service.sessions = {}
service.last_error = "agent-deck unavailable"
bar.rebuild()
assert bar.get_visible() and bar.icon_button.get_visible()

service.last_error = ""
service.sessions = {
    "one": AgentSession(
        id="one",
        title="Trident",
        status="running",
        path="/tmp/trident",
        tool="codex",
    ),
    "two": AgentSession(
        id="two",
        title="Trading-Z",
        status="error",
        path="/tmp/trading-z",
        tool="codex",
    ),
}
bar.rebuild()
bar._open_popover()
flush_events()
assert bar.dropdown.get_visible()

bar._close_dropdown()
flush_events()
assert bar.get_visible()
assert bar.icon_button.get_visible()
assert not bar.dropdown.get_visible()

bar._open_popover()
flush_events()
assert bar.get_visible()
assert bar.icon_button.get_visible()
assert bar.dropdown.get_visible()

bar.dropdown.destroy()
print("AgentSessionBar open-close-reopen self-check passed")
