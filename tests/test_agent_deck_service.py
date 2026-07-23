#!/usr/bin/env python3
"""Small runnable check for Agent Deck ordering, runs, and notification dedupe."""

import os
import sys
import tempfile
from pathlib import Path

os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp(prefix="trident-agent-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.agent_deck import AgentDeckService, AgentSession, normalize_agent_tool

for raw, expected in {
    "codex": "codex",
    "/usr/bin/codex-cli --quiet": "codex",
    "claude code": "claude",
    "claude-code": "claude",
    "open code": "opencode",
    "open-code": "opencode",
    "opencode": "opencode",
    "pi-cli": "pi",
    "/home/me/bin/piv --profile fast": "pi",
    "hermes-agent-cli": "hermes",
}.items():
    assert normalize_agent_tool(raw) == expected

assert AgentSession.from_json({"id": "1", "tool": "shell", "command": "piv"}).tool == "pi"


def session(status: str) -> AgentSession:
    return AgentSession(id="agent-1", title="Agent", status=status)


service = AgentDeckService(3)
service._initialized = True
service.sessions = {"agent-1": session("running")}
service._start_run(service.sessions["agent-1"])
events = []
service.connect("attention-required", lambda _service, event: events.append(event))

service._apply_snapshot({"agent-1": session("waiting")})
assert [event.event_type for event in events] == ["waiting_for_input"]

# Same snapshot must not emit again.
service._apply_snapshot({"agent-1": session("waiting")})
assert len(events) == 1

service._apply_snapshot({"agent-1": session("running")})
first_resumed_run = service.runs["agent-1"].run_id
service._apply_snapshot({"agent-1": session("error")})
assert events[-1].event_type == "run_error"
assert service.runs["agent-1"].run_id == first_resumed_run
assert service.runs["agent-1"].finished_at is not None

# Filesystem event bursts collapse into one refresh.
refreshes = []
service.refresh = lambda: refreshes.append(True)
service._refresh_from_event()
assert refreshes == [True]

print("AgentDeckService self-check passed")
