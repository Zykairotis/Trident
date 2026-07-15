# Change Log

## 2026-07-14 — Kanban persistence, editing, and secret-note controls

Fixed Kanban reliability and expanded note UX after UI-debug reports that notes did not stick, column titles were fixed, and the inline editor would not accept typing.

### Fixed

- **Persistence wipe bug:** loading the board destroyed rows, and each row's `destroy` handler saved an empty board to disk before notes were re-added. That left `~/.kanban.json` empty across restarts.
- **Inline editor typing:** TextView focus under the layer-shell notch was unreliable. The editor now reasserts exclusive keyboard mode, grabs focus, and places the caret so typing works immediately.
- **Network menu double-click closed Dashboard:** the Wi‑Fi chevron (`#network-menu-button`) called `open_notch("network_applet")`, whose toggle path ran `close_notch()` on a second click (Escape-like). It now switches the applet stack in place, matching Bluetooth's `show_bt()`.

### Changed

- Kanban storage moved from `~/.kanban.json` to **SQLite** at `~/.config/trident/kanban.db`.
- Full-board writes are atomic (transactional replace) so a crash mid-save cannot leave an empty board.
- Legacy JSON is migrated once on first open and renamed to `~/.kanban.json.bak`.
- Saves are debounced and suppressed during load so destroy/rebuild cannot thrash the database.
- Column headers (To Do / In Progress / Done, etc.) are **click-to-rename** (Enter commits, Esc cancels).

### Added

- **Eye toggle** on notes and in the inline editor: user-controlled show/hide of content. No automatic “API key” detection — the toggle works before or after typing/pasting.
- Masked display (`••••`) when hidden; full text remains stored and is used for copy/drag.
- **Copy** button on each note (`wl-copy`).
- **Shift+click copy:** paste into the last active window via `wtype` Ctrl+V (ydotool fallback), temporarily releasing exclusive keyboard mode.
- Icons: `eye`, `eye_off`, `copy` in `modules/icons.py`.
- Kanban CSS for title entry, masked notes, and editor text view.

### Files

- `modules/kanban.py` — rewrite (store, UI, focus, eye/copy/paste)
- `modules/widgets.py` — `show_network_applet()` no longer toggle-closes the notch
- `modules/dashboard.py` — pass `notch` into `Kanban` for shift-paste
- `modules/icons.py` — eye / eye-off / copy
- `styles/kanban.css` — title entry, masked/secret styles

### Usage

1. Open Dashboard → Kanban (`Super+N` or the switcher).
2. Click **+** to add a note; type and press Enter (Shift+Enter for newline).
3. Use the **eye** to mask secrets; toggle anytime.
4. **Copy** for clipboard; **Shift+Copy** to paste into the previous window.
5. Double-click a note to edit; click a column title to rename.
6. Data survives Trident restarts in `~/.config/trident/kanban.db`.

### Validation

- `modules/kanban.py`, `modules/icons.py`, and `modules/dashboard.py` compile successfully.
- SQLite round-trip verified (hidden flag + text preserved).
- Trident restarted via `killall trident` + `uwsm-app` after the change.

---

## 2026-07-14 — UI Debug Picker

Added a dropper-first UI debugging mode for quickly identifying Trident widgets and reporting layout problems.

### Added

- `misc_debug_ui` master setting for enabling UI debugging.
- One-shot dropper/picker mode with the `Super+Ctrl+I` hotkey.
- Eyedropper control in the Toolbox when debug mode is enabled.
- Crosshair cursor while picking.
- Hover highlighting for the widget under the pointer.
- Upper-right identity HUD positioned below the top bar.
- Safe keyboard selection with `Enter`; the underlying button is not activated.
- `Esc` cancellation and runtime cancel support.
- Detailed widget diagnostics, including:
  - CSS selector and widget name
  - GTK type and indexed parent path
  - Allocation, requested, and preferred dimensions
  - Position, alignment, expansion, margins, visibility, and opacity
  - Icon dimensions or label content when available
  - Best-effort owning module and exact `file:line` source references
- Automatic clipboard copy of the full diagnostic block after selection.
- Persistent selection log at `~/.cache/trident/ui-debug.log`.
- Runtime API through `fabric-cli`:

  ```bash
  fabric-cli exec trident 'ui_debug.enable()'
  fabric-cli exec trident 'ui_debug.disable()'
  fabric-cli exec trident 'ui_debug.toggle()'
  fabric-cli exec trident 'ui_debug.arm_dropper()'
  fabric-cli exec trident 'ui_debug.cancel()'
  fabric-cli eval trident 'ui_debug.dump_last()'
  fabric-cli exec trident 'ui_debug.copy_last()'
  ```

- Compact-bar support using Hyprland cursor-position polling, so always-visible widgets such as workspace, disk/RAM/GPU, Bluetooth, microphone, and clock items can be inspected without opening a menu.
- Temporary Hyprland `ui-debug` submap for keyboard selection/cancellation, returning to the default submap after selection or cancellation.
- Documentation in [`docs/ui-debug.md`](docs/ui-debug.md) and a README entry describing invocation and workflow.

### Usage

1. Press `Super+Ctrl+I`.
2. Hover the Trident element to preview its identity.
3. Press `Enter` to select it safely.
4. Paste the copied diagnostic block into an issue or chat.
5. Press `Esc` to cancel without selecting anything.

The diagnostic output identifies the exact widget, dimensions, ancestor path, and source location so UI issues can be fixed without guessing.

### Validation

- `utils/ui_debug.py` compiles successfully.
- `git diff --check` passes.
- Hyprland configuration errors were cleared.
- Trident was restarted with `TRIDENT_DEBUG_UI=1` and debug mode enabled.

### Notes

- `Enter` is the preferred selection method because it cannot trigger the inspected widget's normal click action.
- Right-click cancellation may not be intercepted on every compact-bar surface; use `Esc` when needed.
- The picker is scoped to Trident/Fabric/GTK surfaces and does not inspect arbitrary external applications.

## 2026-07-14 — Kanban Inline Editor Focus Fix

- Restored focus to a selected focusable widget after the picker consumes its
  selection click.
- Kanban `TextView` editors now accept typing immediately after inspection;
  holding the mouse button is no longer required.
- Trident was restarted with debug mode enabled after the fix.

## 2026-07-14 — Kanban Long-Text Width Fix

- Corrected confirmed-note wrapping to use `Pango.WrapMode.WORD_CHAR`, the
  enum required by `Gtk.Label`. The previous `Gtk.WrapMode` value belongs to
  `Gtk.TextView` and caused long tokens to remain effectively unwrapped.
- Capped confirmed-note labels to a 30-character natural width so their text
  wraps inside a column instead of increasing the Dashboard and Notch width.
- Added an editor scroller width-request boundary. Temporary `Gtk.TextView`
  line requisitions can no longer propagate through the homogeneous Kanban
  grid while text is being entered.
- Verified unbroken strings from 20 through 2000 characters: editor width
  remains constant, confirmed notes remain bounded, and the three-column grid
  no longer grows with content length.

## 2026-07-15 — Optional Glass UI / UX

- Added a persistent **Glass UI / UX** toggle to Settings → Miscellaneous,
  available through the existing `Super+I` Settings shortcut.
- Added separate `trident-bar` and `trident-notch` layer-shell namespaces with
  generated Hyprland blur rules.
- Added one primary translucent notch shell, transparent page roots, secondary
  dashboard cards, stronger controls, scoped launcher/clipboard materials, and
  separate Pills/Dense/Edge bar treatments.
- Added blur size, blur passes, and vibrancy configuration while keeping every
  glass material color in the single Matugen/Fabric `:vars` pipeline.
- Restored the original layer animation behavior with `no_anim = true` for the
  Bar, Notch, and remaining Fabric surfaces. Glass blur remains enabled.
- Removed nested per-widget drop shadows from glass mode to prevent dark halos
  around translucent elements.
- Split the compact notch capsule (34% tint) from the expanded shell (26%),
  reduced cards to 14%, modules to 22%, controls to 40%, and popups to 70%.
- Made notch corner widgets transparent in glass mode and flattened decorative
  Dashboard regions so blur is not covered by stacked dark surfaces.
- Fixed stale Bar position/orientation/inversion classes and corrected the
  `--surface-bright` CSS variable typo.
- Removed unscoped HyprVoice `decoration` and `animations` blocks from the main
  Hyprland configuration. They were globally overriding Trident's generated
  blur from `8/2` to an effectively invisible `1/1` kernel.
- Fixed the plain GTK system tray so it receives `glass-module`, and added an
  explicit `glass-popup` class/selector for tray menus that live outside the
  Bar's GTK ancestry.
- Changed compositor blur to an opt-in model: a generated catch-all
  `no_blur` window rule keeps terminals, browsers, and every ordinary client
  sharp, while only the named `trident-bar` and `trident-notch` layer surfaces
  are opted into blur.

## 2026-07-15 — Clipboard History Display Limit and Cancellation

- Limited Trident's Clipboard History panel to the newest 50 entries while
  leaving the complete `cliphist` database untouched.
- Added session and render generation tokens so worker, batch, search, scroll,
  and image-preview callbacks become harmless immediately after the panel is
  closed or a newer render starts.
- Correctly stores and removes the active GLib batch handler instead of leaving
  `_arranger_handler` at zero.
- Preserves a completed 50-widget view between opens and reuses it when the
  newest clipboard entries have not changed.
- Fixed filtered keyboard selection to operate on the displayed filtered list
  rather than indexing the unfiltered clipboard list.
- Verified against a 750-entry database: 50 items are displayed, cached reopen
  avoids reconstruction, and a 50 ms open-close leaves no hidden work running.
