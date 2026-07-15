# Trident

<p align="center">
  <strong>A fast, customizable desktop shell for Hyprland.</strong><br>
  Maintained by <a href="https://github.com/Zykairotis">Zykairotis</a>.
</p>
<p align="center">
  <sub><sup><img src="https://raw.githubusercontent.com/Tarikul-Islam-Anik/Telegram-Animated-Emojis/main/Activity/Sparkles.webp" alt="Sparkles" width="25" height="25"/></sup></sub>
  <a href="https://github.com/hyprwm/Hyprland">
    <img src="https://img.shields.io/badge/A%20hackable%20shell%20for-Hyprland-0092CD?style=for-the-badge&logo=linux&color=0092CD&logoColor=D9E0EE&labelColor=000000" alt="A hackable shell for Hyprland">
  </a>
  <a href="https://github.com/Fabric-Development/fabric/">
    <img src="https://img.shields.io/badge/Powered%20by-Fabric-FAFAFA?style=for-the-badge&logo=python&color=FAFAFA&logoColor=D9E0EE&labelColor=000000" alt="Powered by Fabric">
  <sub><sup><img src="https://raw.githubusercontent.com/Tarikul-Islam-Anik/Telegram-Animated-Emojis/main/Activity/Sparkles.webp" alt="Sparkles" width="25" height="25"/></sup></sub>
  </a>
  </p>

<div align="center">

[![GitHub stars](https://img.shields.io/github/stars/Zykairotis/Trident?style=for-the-badge&logo=github&color=FFB686&logoColor=D9E0EE&labelColor=292324)](https://github.com/Zykairotis/Trident/stargazers)
[![Hyprland](https://img.shields.io/badge/Made%20for-Hyprland-pink?style=for-the-badge&logo=linux&logoColor=D9E0EE&labelColor=292324&color=C6A0F6)](https://hyprland.org/)
[![Maintained](https://img.shields.io/badge/Maintained-Yes-blue?style=for-the-badge&logo=linux&logoColor=D9E0EE&labelColor=292324&color=3362E1)]()

</div>
<h2><sub><img src="https://raw.githubusercontent.com/Tarikul-Islam-Anik/Animated-Fluent-Emojis/master/Emojis/Objects/Camera%20with%20Flash.png" alt="Camera with Flash" width="25" height="25" /></sub> Screenshots</h2>
<table align="center">
  <tr>
    <td colspan="4"><img src="assets/screenshots/1.png"></td>
  </tr>
  <tr>
    <td colspan="1"><img src="assets/screenshots/2.png"></td>
    <td colspan="1"><img src="assets/screenshots/3.png"></td>
    <td colspan="1" align="center"><img src="assets/screenshots/4.png"></td>
    <td colspan="1" align="center"><img src="assets/screenshots/5.png"></td>
  </tr>
</table>

<h2><sub><img src="https://raw.githubusercontent.com/Tarikul-Islam-Anik/Animated-Fluent-Emojis/master/Emojis/Objects/Package.png" alt="Package" width="25" height="25" /></sub> Installation</h2>

> [!NOTE]
>
> - You need a functioning Hyprland installation. <br>
> - You need to install plasma-browser-integration for mpris and cava to work as it is intended <br>
> - Full dependency inventory, Arch/Ubuntu/other steps, feature map, and verification: **[install.md](install.md)**

### Dependency lists

| File | Purpose |
| --- | --- |
| [`requirements.txt`](requirements.txt) | Python / pip packages |
| [`requirements-arch.txt`](requirements-arch.txt) | Arch pacman + AUR packages |
| [`requirements-ubuntu.txt`](requirements-ubuntu.txt) | Ubuntu/Debian apt-oriented packages |
| [`install.md`](install.md) | Complete install guide (all distros, tools, GI, scripts) |

### Arch Linux

> [!TIP]
>
> - This command also works for updating an existing installation!!! <br>
> - If you see a transparent bar just change the wallpaper from notch > wallpaper as then it would gen color configs

```bash
curl -fsSL https://raw.githubusercontent.com/Zykairotis/Trident/main/install.sh | bash
```

### Manual installation (summary)

1. Install system packages from [`requirements-arch.txt`](requirements-arch.txt) or [`requirements-ubuntu.txt`](requirements-ubuntu.txt) (see [install.md](install.md) for Fedora/others and tools that must be built from source).
2. Install Python deps:

   ```bash
   cd ~/.config/trident
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   pip install git+https://github.com/Fabric-Development/fabric.git
   ```

3. Install fonts (Zed Sans + bundled Tabler Icons), `chmod +x scripts/*.sh`, source `config/hypr/trident.conf` from Hyprland.
4. Run:

   ```bash
   git clone https://github.com/Zykairotis/Trident.git ~/.config/trident
   uwsm-app ~/.config/trident/.venv/bin/python ~/.config/trident/main.py
   ```

Core stack: [Fabric](https://github.com/Fabric-Development/fabric), [fabric-cli](https://github.com/Fabric-Development/fabric-cli), [Gray](https://github.com/Fabric-Development/gray), Hyprland tools (`hypridle`, `hyprlock`, `hyprpicker`, `hyprshot`, `hyprsunset`), `swww`, `matugen`, `cliphist`, `cava`, `playerctl`, `brightnessctl`, `wl-clipboard`, `uwsm`, and more — full command list in [install.md §12](install.md#12-external-commands-used).

<h2>Using this configuration</h2>

The active Hyprland integration is loaded from
`config/hypr/trident.conf`.

| Shortcut | Action |
| --- | --- |
| <kbd>Super</kbd> + <kbd>A</kbd> | Open the application drawer |
| <kbd>Super</kbd> + <kbd>D</kbd> | Open the dashboard |
| <kbd>Ctrl</kbd> + <kbd>Tab</kbd> | Move to the next dashboard section |
| <kbd>Super</kbd> + <kbd>V</kbd> | Open clipboard history |
| <kbd>Super</kbd> + <kbd>Tab</kbd> | Open workspace overview |
| <kbd>Super</kbd> + <kbd>Shift</kbd> + <kbd>B</kbd> | Reload CSS |
| <kbd>Super</kbd> + <kbd>Alt</kbd> + <kbd>B</kbd> | Restart Trident |
| <kbd>Super</kbd> + <kbd>I</kbd> | Open Trident Settings (Glass UI toggle is under Miscellaneous) |
| <kbd>Super</kbd> + <kbd>Ctrl</kbd> + <kbd>I</kbd> | Arm the UI Debug Picker |

Clipboard History keeps the full system `cliphist` database but displays only
the newest 50 entries in Trident to keep `Super+V` responsive.

### Application drawer

The drawer is a compact `500 x 380` keyboard-first palette. It searches
application names, generic names, and descriptions.

- Type ordinary words for case-insensitive multi-token search.
- Wrap a Python regular expression in `/.../` for regex search.
- Prefix an expression with `=` to use the calculator.
- Prefix a conversion with `;` to use the converter.
- Use <kbd>Up</kbd>/<kbd>Down</kbd> to select, <kbd>Enter</kbd> to open,
  <kbd>Shift</kbd>+<kbd>Enter</kbd> to pin, and <kbd>Esc</kbd> to close.

Regex examples:

```text
/firefox|zen/
/^android/
/terminal.*emulator/
```

Regex mode starts only after the closing `/`. An invalid or unfinished pattern
is treated as ordinary text, so it cannot crash the drawer.

### Glass UI

Open Settings with <kbd>Super</kbd>+<kbd>I</kbd>, choose **Miscellaneous**, and
toggle **Glass UI / UX**. Select **Apply & Reload** to regenerate the named
Hyprland layer rules and restart Trident. The full material hierarchy and
troubleshooting steps are documented in [docs/glass-ui.md](docs/glass-ui.md).

### Logs and troubleshooting

To identify a Trident UI element, enable **UI Debug Mode** in Settings →
Miscellaneous and press <kbd>Super</kbd>+<kbd>Ctrl</kbd>+<kbd>I</kbd>. Hover an
element and left-click to copy its widget path, geometry, layout state, and
source references. See [docs/ui-debug.md](docs/ui-debug.md) for the complete
picker and `fabric-cli` guide.

For a development restart with a persistent live log:

```bash
cd ~/.config/trident
mkdir -p logs
killall trident 2>/dev/null || true
uwsm-app .venv/bin/python main.py >> logs/trident-live.log 2>&1 &
disown
```

Follow the log in real time:

```bash
tail -F ~/.config/trident/logs/trident-live.log
```

See [OPTIMIZATIONS.md](OPTIMIZATIONS.md) for the implementation notes,
performance rationale, and maintenance constraints for this customized build.

<h2><sub><img src="https://raw.githubusercontent.com/Tarikul-Islam-Anik/Animated-Fluent-Emojis/master/Emojis/Travel%20and%20places/Rocket.png" alt="Rocket" width="25" height="25" /></sub> Roadmap</h2>

- [x] App Launcher
- [x] Bluetooth Manager
- [x] Calculator
- [x] Calendar
- [x] Clipboard Manager
- [x] Color Picker
- [x] Customizable UI
- [x] Dashboard
- [x] Dock
- [x] Emoji Picker
- [x] Kanban Board
- [x] Network Manager
- [x] Notifications
- [x] OCR
- [x] Full Gui Config
- [x] Better Desktop Widgets
- [x] Gui Updater and update notifier
- [x] Pins
- [x] Power Manager
- [x] Power Menu
- [x] Screen Recorder
- [x] Screenshot
- [x] Settings
- [x] System Tray
- [x] Terminal
- [x] Tmux Session Manager
- [x] Update checker
- [x] Vertical Layout
- [x] Wallpaper Selector
- [x] Workspaces Overview
- [ ] Multi-monitor support
- [ ] Multimodal AI Assistant
- [ ] OSD
- [ ] OTP Manager

## Maintainer

Trident is maintained by [Zykairotis](https://github.com/Zykairotis).

## Contributors

<a href="https://github.com/Zykairotis/Trident/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=Zykairotis/Trident" alt="Trident contributors" />
</a>

## Star History

[![Star History Chart](https://api.star-history.com/svg?repos=Zykairotis/Trident&type=Date)](https://star-history.com/#Zykairotis/Trident&Date)
