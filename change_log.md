# Changelog

Local development log for Trident. Newest first. Format: date heading, short summary, then **Added / Changed / Fixed**. User-facing only — no validation dumps or file inventories.

---

## 2026-07-27 — Clipboard Shift+Enter paste (terminals)

### Bug report

**Symptom:** Super+V clipboard history opened fine, but **Shift+Enter** / **Shift+click** paste into the last active app often did nothing, or pasted the **wrong** (previous) text. Failure was worst in **terminals** (WezTerm, including `wezterm-scratchpad`); browsers/other GUI apps were more reliable.

**Root cause:**

1. Hyprland `sendshortcut` returned `ok` for terminals without the emulator actually pasting, so Trident short-circuited and never ran `wtype` / `ydotool`.
2. Some terminal classes (e.g. `wezterm-scratchpad`) were not recognized → plain Ctrl+V instead of Ctrl+Shift+V.
3. Paste keys could fire before `wl-copy` ownership settled → previous clipboard contents inserted.
4. Focus-restore verify timeout dropped the paste callback entirely.
5. Shift+Enter preferred the hovered row over the keyboard selection.

### Fixed

- Terminals skip `sendshortcut` and use delayed **Ctrl+Shift+V** via `wtype`, then `ydotool`
- Broader terminal class matching (scratchpads / renamed clients)
- Wait for clipboard settle after `cliphist decode` → `wl-copy` before closing the panel
- Extra inject delay after focus restore (longer for terminals); re-focus target before key inject
- Focus restore still hands off paste when verify does not confirm focus in time
- Shift+Enter prefers keyboard selection over pointer hover

### Changed

- Regression tests for terminal matching, clipboard settle, selection preference, and paste fallback order

---

## 2026-07-18 — Agent Deck desktop control

Agent Deck sessions now stay visible in the top bar, open into an anchored action dropdown, and share one live service with a dedicated dashboard page and lifecycle notifications.

### Added

- Persistent top-bar Agent Deck strip sourced directly from `agent-deck list --json`
- Wheel navigation through Agent Deck sessions, with selected session preserved by ID
- Tool-specific transparent SVG marks for Codex, Claude, Pi, OpenCode, Gemini, Cursor, and Hermes
- Group status counters and four configurable counter layouts
- Anchored session dropdown with Attach, recent output, refresh, and selected-session focus
- Dedicated **Agents** dashboard page using the same session cards and live snapshot
- One shared Agent Deck polling service with synthetic run tracking, transition signals, safe CLI actions, and persistent notification deduplication
- Native Trident lifecycle popups for waiting, errors, and unexpected stops
- Super+I settings for Agent Deck visibility, polling interval, and persistent horizontal, pills, attention-only, or vertical counters

### Changed

- Recent agent output loads only on demand and is bounded in the UI
- Broken notification image paths now fall back safely instead of terminating Trident
- Active-window and Agent Deck strips expose wheel navigation without opening the notch or dashboard

---

## 2026-07-16 — Active-window styles, Shift-paste, theme sync

Compact notch can pick a center title shape. Clipboard Shift-paste targets the window that was active when the panel opened. Matugen palette can push into Dolphin and Telegram.

### Added

- **Center Active-Window Style** picker in Settings (Layout): Capsule, Workspace, Orbit, Frame, Arc, ArchFlow V1, ArchFlow V2 — with SVG previews under `assets/active-window-styles/`
- `active_window_style` config key (default `Capsule`)
- ArchFlow layouts: separated circle+oval (V1) and overlaid circle flowing into the oval (V2)
- Clipboard **Shift+click / Shift+Enter** paste into the remembered previous window (`wtype`, ydotool fallback); terminal classes get special handling
- `scripts/sync-dolphin-theme.py` — KDE/Qt/Kvantum colors from live `styles/colors.css`
- `scripts/sync-telegram-theme.py` — Telegram Desktop theme from the same palette
- Glass layer rule for the notification namespace
- Notification glass treatment and expanded notch glass CSS

### Changed

- Apply & Reload dedupes Trident `source` lines in `hyprland.conf` (stops double keybinds)
- Restart prefers project `.venv` Python over a bare `python`
- Launcher footer keyboard-hint row removed (keeps the drawer compact)
- Wallpaper browser expanded (larger local work on load/preview path)

### Fixed

- Player module edge cases around compact media state
- Notification glass namespace not covered by blur rules

---

## 2026-07-15 — Glass UI and clipboard performance

Optional glass materials for Bar/Notch, compositor blur scoped so only Trident blurs. Clipboard history capped and cancellable so large histories stay snappy.

### Added

- **Glass UI / UX** toggle in Settings → Miscellaneous (`Super+I`)
- Separate `trident-bar` / `trident-notch` layer namespaces with generated blur rules
- Blur size, passes, and vibrancy controls (colors stay on the Matugen `:vars` pipeline)
- Opt-in blur model: catch-all `no_blur` for normal clients; only named Trident layers blur
- Clipboard display limit of **50** newest entries (full `cliphist` DB untouched)
- Session/render generation tokens so worker, batch, search, and image callbacks die on close or re-render

### Changed

- Compact notch capsule tint vs expanded shell, cards, modules, controls, popups (lighter glass stack)
- Nested per-widget drop shadows removed in glass mode (no dark halos)
- System tray gets `glass-module`; tray menus get `glass-popup`
- Completed 50-item clipboard view reused across opens when history is unchanged

### Fixed

- Stale Bar position/orientation/inversion classes
- `--surface-bright` CSS variable typo
- Unscoped HyprVoice `decoration`/`animations` blocks overriding Trident blur (`8/2` → invisible `1/1`)
- Clipboard keyboard selection indexing the unfiltered list after search
- `_arranger_handler` left at zero instead of storing/removing the GLib batch id

---

## 2026-07-14 — Kanban, UI debug picker

Kanban no longer wipes on load; notes can be masked and Shift-pasted. Dropper-first UI debug mode for layout work.

### Added

#### Kanban

- SQLite store at `~/.config/trident/kanban.db` (atomic full-board writes)
- One-shot migrate from `~/.kanban.json` → `.bak`
- **Eye** toggle to mask note content (`••••`); full text still stored/copied
- **Copy** (`wl-copy`) and **Shift+Copy** paste into the previous window (`wtype` / ydotool)
- Click-to-rename column headers (Enter commit, Esc cancel)
- Icons: `eye`, `eye_off`, `copy`

#### UI debug picker

- Master setting `misc_debug_ui`
- One-shot dropper: `Super+Ctrl+I` (Toolbox eyedropper when enabled)
- Hover highlight, identity HUD, `Enter` select (no click-through), `Esc` cancel
- Diagnostics: CSS name, GTK type, parent path, allocation, module `file:line`
- Auto-copy result; log at `~/.cache/trident/ui-debug.log`
- Compact-bar picking via Hyprland cursor polling + temporary `ui-debug` submap
- Docs: [`docs/ui-debug.md`](docs/ui-debug.md)

  ```bash
  fabric-cli exec trident 'ui_debug.enable()'
  fabric-cli exec trident 'ui_debug.arm_dropper()'
  fabric-cli eval  trident 'ui_debug.dump_last()'
  ```

### Fixed

- **Persistence wipe:** load destroyed rows; each `destroy` handler wrote an empty board before notes were re-added
- Inline `TextView` focus under layer-shell (exclusive keyboard + caret)
- Network Wi‑Fi chevron double-click closed the Dashboard (toggle path); now stack-switches like Bluetooth
- Confirmed notes used wrong wrap enum (`Gtk.WrapMode` vs `Pango.WrapMode.WORD_CHAR`) — long tokens blew out Dashboard/Notch width
- Editor scroller width request so typing cannot expand the homogeneous grid
- Picker selection click stole focus from Kanban editor (typing needed a held mouse button)

### Changed

- Kanban saves debounced and suppressed during load
- Confirmed notes capped to ~30-char natural width for column wrapping

### Usage (quick)

| Feature | How |
| --- | --- |
| Kanban | Dashboard → Kanban (`Super+N`); **+** add; eye mask; Copy / Shift+Copy |
| UI debug | Enable in Settings or `TRIDENT_DEBUG_UI=1`; `Super+Ctrl+I` → hover → `Enter` |
| Glass | Settings → Miscellaneous → Glass UI / UX; Apply & Reload |

---

## Notes for maintainers

- Prefer this file for **why** and **user effect**. Implementation detail lives in commits/PRs.
- Mark WIP entries `*(uncommitted)*` until they land on the branch.
- Drop Validation / Files sections unless the change is hard to reverse without them.
- Keep bullets short; one idea per line.
