# Trident customization and optimization notes

This document describes the local UI and performance work applied to this
Trident configuration. It is intended both as a changelog and as a set
of constraints for future maintenance.

## Goals

- Preserve smooth notch and dashboard animations under terminal or browser load.
- Keep the application drawer compact, dark, and keyboard-first.
- Avoid expensive GTK widget construction during drawer transitions.
- Prevent rapidly changing terminal titles from triggering unrelated shell work.
- Keep the compact notch width stable for long browser and media titles.

## Application drawer

Files: `modules/launcher.py`, `styles/launcher.css`, and `modules/notch.py`.

### Interface

- The horizontal title and application-count band was removed. Search is now
  the first control in the drawer.
- The drawer is `500 x 380` pixels in the centered horizontal layout.
- The palette uses a near-black graphite surface with restrained accent color.
- Application rows use 28-pixel icons and a 38-pixel minimum height.
- Descriptions remain visible to distinguish applications with similar names.
- The footer documents keyboard navigation without taking significant space.

### Search syntax

Ordinary input performs case-insensitive, multi-token search over cached desktop
application metadata:

```text
network config
android studio
```

Input wrapped in slashes is compiled as a case-insensitive Python regular
expression:

```text
/alacritty|kitty/
/^advanced/
/browser.*web/
```

The closing slash deliberately activates regex mode. Invalid or incomplete
patterns fall back to literal search. Calculator (`=`) and conversion (`;`)
modes retain their existing behavior.

### Rendering strategy

Desktop metadata is indexed once. GTK buttons and icon pixbufs are created only
when a result enters the rendered page:

- Initial render batch: 12 rows.
- Additional batches are appended near the end of the scroll region.
- Search input is coalesced with a 35 ms GLib timeout.
- Closing the drawer reduces the rendered set back to the first batch before
  the crossfade begins.
- Cached desktop application objects are shared with the notch rather than
  rescanned for the launcher.

Do not eagerly build every application row during startup or drawer opening.
That reintroduces frame drops during the open and close animations.

## Compact notch and active-window titles

File: `modules/notch.py`.

The original Fabric active-window widget queried and recreated more state than
needed for rapidly changing terminal titles. It was replaced with a lightweight
button driven by the existing Hyprland event connection.

- Title-only events do not query `hyprctl`.
- Updates are throttled to 250 ms and deferred while the expanded notch is open.
- Spinner characters used by streaming terminal tools are stripped.
- Application icons are resolved once per window class and cached.
- The title label is kept as one persistent `Gtk.Label`; updates call
  `set_text()` instead of recreating the label.
- Natural width is capped at 30 characters with end ellipsization.
- The full title remains available as a tooltip.

The persistent-label detail is important. `Gtk.Button.set_label()` replaces its
internal label and discards ellipsization and width properties, allowing long
Zen/YouTube titles to stretch the entire notch.

## Dock event-storm fix

File: `modules/dock.py`.

Streaming terminals can emit active-window title events many times per second.
Those events previously caused a full dock rebuild, desktop application rescan,
and several `hyprctl` subprocesses. The dock now follows these rules:

- Rebuild only on `openwindow` and `closewindow` events.
- Coalesce bursts of real window events into one update.
- Reuse the cached desktop application map.
- Query clients, active window, workspace, and monitors through Fabric's
  existing Hyprland socket connection.
- Never spawn `hyprctl` for dock occlusion checks.
- Run the standalone dock occlusion check every 750 ms instead of every 250 ms.

Do not reconnect dock rebuilding to `activewindow`; its payload includes title
changes and will recreate the original performance problem.

## Animation and background-work policy

Files: `modules/notch.py`, `modules/dashboard.py`, `modules/cavalcade.py`,
`modules/player.py`, and `main.py`.

- The main notch keeps its crossfade and interpolated-size animation at 260 ms.
- Dashboard section changes keep the original slide style at 260 ms.
- Cava runs with a lower process priority (`nice 10`).
- Cava samples stop scheduling GTK redraws while an expanded notch view is open.
- The visualizer resumes after the close transition completes.
- The UWSM application scope is assigned `CPUWeight=1000` when possible, giving
  short GTK frame bursts priority over CPU-heavy terminal work.

These changes reduce contention without removing the animations. Avoid adding
per-row entrance animations to the launcher: animating many GTK rows at once is
noticeably more expensive than animating the single outer stack.

## Observed performance

After removing the dock event storm, profiling under a busy streaming terminal
showed typical average frame times around:

| Interaction | Typical average frame time |
| --- | ---: |
| Open application drawer | about 10 ms |
| Open dashboard | about 12 ms |
| Change dashboard section | about 7-10 ms |

Individual frames can still vary with compositor, GPU, terminal, and scheduler
load. These figures describe this machine and are not a formal benchmark.

## Running and diagnostics

The active Hyprland file sources `config/hypr/trident.conf`. The shell is
started with the project virtual environment:

```bash
uwsm-app ~/.config/trident/.venv/bin/python \
  ~/.config/trident/main.py
```

For a restart that records a live development log:

```bash
cd ~/.config/trident
mkdir -p logs
killall trident 2>/dev/null || true
uwsm-app .venv/bin/python main.py >> logs/trident-live.log 2>&1 &
disown
```

Follow that log with:

```bash
tail -F ~/.config/trident/logs/trident-live.log
```

Useful checks after launcher or notch changes:

```bash
.venv/bin/python -m py_compile modules/launcher.py modules/notch.py
git diff --check
fabric-cli evaluate trident \
  "(notch.launcher.get_allocated_width(), notch.launcher.get_allocated_height())"
```

Expected centered launcher allocation: `(500, 380)`.
