# Trident — Installation Guide

Complete dependency and install reference for **Arch Linux**, **Ubuntu/Debian**, and **other** distros.

Trident is a **Hyprland** desktop shell powered by **[Fabric](https://github.com/Fabric-Development/fabric)**. It will not run under other compositors without major changes.

---

## Table of contents

1. [Prerequisites](#1-prerequisites)
2. [What Trident needs (inventory)](#2-what-trident-needs-inventory)
3. [Quick install (Arch)](#3-quick-install-arch)
4. [Manual install — Arch](#4-manual-install--arch)
5. [Manual install — Ubuntu / Debian](#5-manual-install--ubuntu--debian)
6. [Manual install — Fedora / openSUSE / others](#6-manual-install--fedora--opensuse--others)
7. [Python environment](#7-python-environment)
8. [Fonts](#8-fonts)
9. [Hyprland integration](#9-hyprland-integration)
10. [First launch](#10-first-launch)
11. [Feature → dependency map](#11-feature--dependency-map)
12. [External commands used](#12-external-commands-used)
13. [GObject / GI libraries](#13-gobject--gi-libraries)
14. [Verification checklist](#14-verification-checklist)
15. [Troubleshooting](#15-troubleshooting)
16. [Uninstall](#16-uninstall)

---

## 1. Prerequisites

| Requirement | Notes |
| --- | --- |
| **Hyprland** | Working session; `hyprctl` must work |
| **Wayland** | Not X11 |
| **Python 3.11+** | 3.12 recommended |
| **systemd --user** | Used for scopes (`uwsm`), idle, power |
| **NetworkManager** | Wi‑Fi panel via `NM` GObject + `nmcli` |
| **PipeWire** (recommended) | Audio mixer / MPRIS / cava |

Optional but recommended:

- AUR helper on Arch (`paru` or `yay`)
- `uwsm` to launch apps in systemd user scopes
- `plasma-browser-integration` for browser MPRIS + cava behaviour

---

## 2. What Trident needs (inventory)

### 2.1 Python packages (`requirements.txt`)

| Package | Used for |
| --- | --- |
| **fabric** (git / AUR) | Entire UI framework |
| `setproctitle` | Process name `trident` + caffeine `trident-inhibit` |
| `psutil` | Metrics / desk widgets |
| `requests` | Weather, updater, unit conversion |
| `toml` | Config loading |
| `ijson` | Emoji JSON streaming |
| `Pillow` | Wallpapers, face icon, settings |
| `numpy` | Launcher calculator |
| `loguru` | Logging across modules |
| `watchdog` | File watch helpers (Fabric / wallpapers) |
| `PyGObject` | GTK3 / GLib / etc. |
| `pycairo` | Drawing, dock, kanban DnD icons |
| `pywayland` | Caffeine idle inhibit (`scripts/inhibit.py`) |
| `PyOpenGL` | Optional shader widgets |

Install:

```bash
pip install -r requirements.txt
pip install git+https://github.com/Fabric-Development/fabric.git
```

On Arch, prefer system packages from `requirements-arch.txt` / `install.sh` instead of fighting pip GI builds.

### 2.2 System packages (by role)

See also:

- [`requirements-arch.txt`](requirements-arch.txt) — pacman/AUR names  
- [`requirements-ubuntu.txt`](requirements-ubuntu.txt) — apt-oriented names  

| Role | Tools / packages |
| --- | --- |
| IPC / CLI | `fabric-cli` |
| System tray | `gray` (Gray GObject 0.1) |
| Launch scope | `uwsm` / `uwsm-app` |
| Wallpaper | `swww`, `swww-daemon` |
| Colors | `matugen` |
| Clipboard history | `cliphist`, `wl-copy`, `wl-paste` |
| Notifications | `notify-send` (`libnotify`) |
| Screenshots | `hyprshot`, `swappy`, `magick` (ImageMagick) |
| OCR | `tesseract` (+ `eng` language data) |
| Color picker | `hyprpicker`, `magick`, `wl-paste` |
| Screen record | `gpu-screen-recorder` |
| Idle lock | `hypridle`, `hyprlock` |
| Night light | `hyprsunset` |
| Brightness | `brightnessctl` |
| Audio visualizer | `cava` |
| Media | `playerctl` (+ GIR) |
| GPU metrics | `nvtop` |
| Power profiles | `powerprofilesctl` (`power-profiles-daemon`) |
| Battery | `upower` |
| Network | NetworkManager + `nmcli` + GIR `NM-1.0` |
| Bluetooth | BlueZ + Fabric Bluetooth (gnome-bluetooth stack) |
| Tmux panel | `tmux` |
| Kanban paste | `wtype` (optional `ydotool`) |
| Idle inhibit alt | `wlinhibit` (optional; caffeine uses pywayland script) |
| Fonts | Tabler Icons (bundled), Zed Sans, emoji, Cantarell, Nerd Symbols |
| WebP icons | `webp-pixbuf-loader` |
| Terminal embed (updater) | VTE 2.91 GIR |
| Layer shell | `GtkLayerShell` 0.1 |

### 2.3 Bundled scripts (need execute bit + deps above)

| Script | Purpose | External tools |
| --- | --- | --- |
| `scripts/screenshot.sh` | Screenshots / mockups | `hyprshot`, `wl-copy`, `magick`, `notify-send`, `xdg-open`, `swappy` |
| `scripts/ocr.sh` | Region OCR | `hyprshot`, `tesseract`, `wl-copy`, `notify-send` |
| `scripts/screenrecord.sh` | Record screen | `gpu-screen-recorder`, `notify-send`, `xdg-open` |
| `scripts/hyprpicker.sh` | Color pick HEX/RGB/HSV | `hyprpicker`, `wl-paste`, `wl-copy`, `magick`, `notify-send` |
| `scripts/gamemode.sh` | Toggle Hypr animations | `hyprctl` |
| `scripts/pomodoro.sh` | Pomodoro timer | `notify-send`, `pgrep`/`pkill` |
| `scripts/inhibit.py` | Caffeine (idle inhibit) | Python `pywayland`, `setproctitle` |

```bash
chmod +x ~/.config/trident/scripts/*.sh
```

---

## 3. Quick install

Arch, Ubuntu, and Debian-family installs:

```bash
curl -fsSL https://raw.githubusercontent.com/Zykairotis/Trident/main/install.sh | bash
```

What `install.sh` does:

1. Uses an existing checkout without overwriting local changes; clean checkouts update with `git pull --ff-only`.
2. Installs packages through `paru`/`yay` on Arch or `apt` on Debian-family systems.
3. Creates a repo-local venv on Debian-family systems and installs Python dependencies.
4. Installs fonts under `${XDG_DATA_HOME:-~/.local/share}/fonts`.
5. Adds one Trident source directive to Hyprland and scans recursively sourced configs for key conflicts.
6. Preserves conflicting user binds and moves only Agent Deck from `Super+Shift+A` to the first free fallback.
7. Creates `~/.current.wall` only when it does not exist. It does not launch Settings or replace Hypridle/Hyprlock configs.

Existing checkout with local work is never pulled automatically. Install `paru` or `yay` before running on Arch. Set `TRIDENT_SKIP_PACKAGES=1` only when dependencies are already installed manually.

> If the bar is transparent, open **Notch → Wallpapers** and pick a wallpaper so matugen regenerates colors.

---

## 4. Manual install — Arch

### 4.1 Clone

```bash
git clone --depth=1 https://github.com/Zykairotis/Trident.git ~/.config/trident
cd ~/.config/trident
```

### 4.2 Packages

```bash
# Official + AUR (example with paru)
paru -S --needed -- \
  brightnessctl cava cliphist fabric-cli-git gnome-bluetooth-3.0 \
  gobject-introspection gpu-screen-recorder hypridle hyprlock hyprpicker \
  hyprshot hyprsunset imagemagick libnotify matugen-bin noto-fonts-emoji \
  nvtop playerctl power-profiles-daemon python-fabric-git python-gobject \
  python-ijson python-numpy python-pillow python-psutil python-pywayland \
  python-requests python-setproctitle python-toml python-watchdog swappy \
  swww-git tesseract tesseract-data-eng tmux ttf-nerd-fonts-symbols-mono \
  unzip upower uwsm vte3 webp-pixbuf-loader wl-clipboard wlinhibit \
  cantarell-fonts ttf-jost wtype

paru -S --needed gray-git
```

Or:

```bash
# Filter comments from the requirements list
paru -S --needed -- $(grep -vE '^\s*(#|$)' requirements-arch.txt)
paru -S --needed gray-git
```

Also ensure **Hyprland** and **NetworkManager** are installed and running.

### 4.3 Python (optional venv)

If you prefer a venv instead of system Python packages:

```bash
cd ~/.config/trident
python -m venv .venv
source .venv/bin/activate
pip install -U pip wheel setuptools
pip install -r requirements.txt
# Fabric is usually already provided by python-fabric-git; only if missing:
# pip install git+https://github.com/Fabric-Development/fabric.git
```

Point Hyprland `exec-once` at the venv interpreter (see `config/hypr/trident.conf`).

### 4.4 Fonts

```bash
# Zed Sans
mkdir -p ~/.local/share/fonts/zed-sans
curl -L -o /tmp/zed-sans.zip \
  https://github.com/zed-industries/zed-fonts/releases/download/1.2.0/zed-sans-1.2.0.zip
unzip -o /tmp/zed-sans.zip -d ~/.local/share/fonts/zed-sans

# Tabler Icons (shipped with repo)
cp -r ~/.config/trident/assets/fonts/* ~/.local/share/fonts/
fc-cache -fv
```

### 4.5 Launch

```bash
chmod +x ~/.config/trident/scripts/*.sh
python ~/.config/trident/config/config.py   # first-time settings / hypr conf write
killall trident 2>/dev/null || true
uwsm-app python ~/.config/trident/main.py &
# or: uwsm-app ~/.config/trident/.venv/bin/python ~/.config/trident/main.py &
```

---

## 5. Manual install — Ubuntu / Debian

Hyprland and several tools are **not** always in default Ubuntu repos. Use the [Hyprland wiki](https://wiki.hyprland.org/) for compositor install, then fill the rest.

### 5.1 Base apt packages

```bash
sudo apt update
sudo apt install -y \
  build-essential git curl unzip \
  python3 python3-pip python3-venv python3-dev \
  pkg-config meson ninja-build cmake \
  python3-gi python3-gi-cairo python3-cairo \
  gir1.2-gtk-3.0 gir1.2-glib-2.0 gir1.2-gdkpixbuf-2.0 gir1.2-pango-1.0 \
  gir1.2-vte-2.91 gobject-introspection libgirepository1.0-dev \
  libcairo2-dev libgtk-3-dev libgtk-layer-shell-dev \
  gir1.2-nm-1.0 network-manager libnm-dev \
  gir1.2-playerctl-2.0 playerctl \
  libnotify-bin xdg-utils upower power-profiles-daemon brightnessctl \
  wl-clipboard tmux imagemagick tesseract-ocr tesseract-ocr-eng \
  bluez pipewire pipewire-pulse wireplumber
```

Install `gir1.2-gtklayershell-0.1` if packaged on your release.

### 5.2 Build / install from upstream (typical on Ubuntu)

| Component | How |
| --- | --- |
| **Hyprland** + **hyprctl** | Distro package, PPA, or [wiki build](https://wiki.hyprland.org/Getting-Started/Installation/) |
| **hypridle / hyprlock / hyprpicker / hyprsunset** | Hyprland ecosystem packages or GitHub releases |
| **hyprshot** | [hyprwm/contrib](https://github.com/hyprwm/contrib) or package |
| **swww** | `cargo install swww` or GitHub release |
| **matugen** | `cargo install matugen` |
| **cliphist** | `go install go.senan.xyz/cliphist@latest` or package |
| **cava** | apt if available, else [source](https://github.com/karlstav/cava) |
| **nvtop** | apt `nvtop` or source |
| **gpu-screen-recorder** | [upstream](https://git.dec05eba.com/gpu-screen-recorder/) |
| **wtype** | apt `wtype` if available |
| **Fabric** | `pip install git+https://github.com/Fabric-Development/fabric.git` |
| **fabric-cli** | [Fabric-Development/fabric-cli](https://github.com/Fabric-Development/fabric-cli) |
| **Gray** | [Fabric-Development/gray](https://github.com/Fabric-Development/gray) — system tray |
| **uwsm** | [Vladimir-csp/uwsm](https://github.com/Vladimir-csp/uwsm) |

### 5.3 Python venv (recommended on Ubuntu)

```bash
git clone --depth=1 https://github.com/Zykairotis/Trident.git ~/.config/trident
cd ~/.config/trident
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip wheel setuptools
pip install -r requirements.txt
pip install git+https://github.com/Fabric-Development/fabric.git
```

System `python3-gi` is used when the venv is created with access to system site packages **or** you install PyGObject against system libraries. If `import gi` fails inside the venv:

```bash
python3 -m venv --system-site-packages .venv
```

### 5.4 Fonts & scripts

Same as [§4.4](#44-fonts) and `chmod +x scripts/*.sh`.

### 5.5 Launch

```bash
source ~/.config/trident/.venv/bin/activate
python ~/.config/trident/config/config.py
# Prefer uwsm if installed:
uwsm-app ~/.config/trident/.venv/bin/python ~/.config/trident/main.py &
# Fallback:
~/.config/trident/.venv/bin/python ~/.config/trident/main.py &
```

---

## 6. Manual install — Fedora / openSUSE / others

Pattern is the same:

1. Install **Hyprland** for your distro.  
2. Install **GTK3**, **gobject-introspection**, **gtk-layer-shell**, **NetworkManager**, **playerctl**, **PipeWire**.  
3. Install Python deps via `requirements.txt` + Fabric from git.  
4. Install CLI tools listed in [§12](#12-external-commands-used) (names vary by distro).  
5. Install **Gray** + **fabric-cli** from Fabric-Development repos.  
6. Wire `config/hypr/trident.conf` into Hyprland.  

### Fedora (hints)

```bash
sudo dnf install python3-gobject python3-cairo gtk3 gtk-layer-shell \
  NetworkManager-libnm playerctl libnotify wl-clipboard ImageMagick \
  tesseract tmux brightnessctl upower
# Hyprland, swww, matugen, fabric: COPR / source / cargo as available
```

### openSUSE (hints)

```bash
sudo zypper install python3-gobject python3-cairo gtk3 \
  NetworkManager libplayerctl libnotify-tools wl-clipboard \
  ImageMagick tesseract-ocr tmux brightnessctl upower
```

### NixOS

Prefer a flake or home-manager module that provides Hyprland + the CLI tools, and run Trident from a Python env with Fabric. Package names differ; use the [command inventory](#12-external-commands-used) as the source of truth.

---

## 7. Python environment

**Minimum:** Python **3.11+**.

```bash
cd ~/.config/trident
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip wheel setuptools
pip install -r requirements.txt
pip install git+https://github.com/Fabric-Development/fabric.git
```

### Import smoke test

```bash
python - <<'PY'
import setproctitle, psutil, requests, toml, ijson, PIL, numpy, loguru, cairo, gi
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gtk, GtkLayerShell
import fabric
print("OK: core imports")
PY
```

Optional but used by features:

```bash
python - <<'PY'
gi.require_version("NM", "1.0")
gi.require_version("Playerctl", "2.0")
gi.require_version("Gray", "0.1")
gi.require_version("Vte", "2.91")
from gi.repository import NM, Playerctl, Gray, Vte
print("OK: optional GI")
PY
```

---

## 8. Fonts

| Font | Why | Install |
| --- | --- | --- |
| **Tabler Icons** | UI icon font (`modules/icons.py`) | Copied from `assets/fonts/` → `${XDG_DATA_HOME:-~/.local/share}/fonts/` |
| **Zed Sans** | UI sans | Download zip → `${XDG_DATA_HOME:-~/.local/share}/fonts/zed-sans` |
| **Noto Color Emoji** | Emoji picker / labels | Distro `noto-fonts-emoji` / `fonts-noto-color-emoji` |
| **Cantarell** | Fallback UI | Distro package |
| **Nerd Fonts Symbols** | Extra symbols | `ttf-nerd-fonts-symbols-mono` etc. |

```bash
fc-cache -fv
fc-list | grep -i tabler
```

---

## 9. Hyprland integration

Trident ships `config/hypr/trident.conf` (binds, exec-once, colors). Your main config must source it:

```conf
# ~/.config/hypr/hyprland.conf
source = ~/.config/trident/config/hypr/trident.conf
```

### Typical exec lines (adjust Python path)

```conf
exec-once = uwsm-app /path/to/python ~/.config/trident/main.py
exec-once = uwsm app -- swww-daemon
exec-once = wl-paste --type text --watch cliphist store
exec-once = wl-paste --type image --watch cliphist store
exec = pgrep -x hypridle >/dev/null || uwsm app -- hypridle
```

### Important keybinds (defaults)

| Shortcut | Action |
| --- | --- |
| `Super+A` | App launcher |
| `Super+D` | Dashboard |
| `Super+V` | Clipboard history |
| `Super+Tab` | Overview |
| `Super+N` | Kanban |
| `Super+S` | Toolbox |
| `Super+Alt+B` | Restart Trident |
| `Super+Shift+B` | Reload CSS |
| `Super+Ctrl+I` | UI Debug picker |
| `Super+I` | Settings GUI |
| `Super+Shift+A` | Agent Deck session picker |

Edit binds via **Settings** or regenerate through `config/settings_utils.py`. Installer follows recursive `source =` directives, detects `bind`, `binde`, `bindl`, `bindm`, and related variants, and never rewrites a conflicting user bind.

Agent Deck integration is optional. Install `agent-deck` separately and keep it on `PATH`. Tool labels/icons normalize Codex, Claude Code, OpenCode, Pi (including custom `piv` command), and Hermes sessions.

**Backup** your existing `hypridle` / `hyprlock` configs before accepting Trident’s templates.

---

## 10. First launch

```bash
# 1) Ensure swww is running
pgrep -x swww-daemon || swww-daemon &

# 2) Fallback wallpaper symlink
ln -sf ~/.config/trident/assets/wallpapers_example/example-1.jpg ~/.current.wall

# 3) Settings / write hypr snippets if needed
python ~/.config/trident/config/config.py

# 4) Start shell
killall trident 2>/dev/null || true
uwsm-app python ~/.config/trident/main.py >> ~/.config/trident/logs/trident-live.log 2>&1 &

# 5) Reload Hyprland after sourcing trident.conf
hyprctl reload
```

Development live log:

```bash
tail -F ~/.config/trident/logs/trident-live.log
```

Restart:

```bash
killall trident; uwsm-app python ~/.config/trident/main.py &
# or Super+Alt+B
```

---

## 11. Feature → dependency map

| Feature | Module / script | Requires |
| --- | --- | --- |
| Bar / notch / dock | `main.py`, `modules/*` | Fabric, GTK3, GtkLayerShell, Hyprland |
| Workspaces / language | `modules/bar.py` | `hyprctl` / Fabric Hyprland service |
| App launcher | `modules/launcher.py` | desktop files, `wl-copy` (calc copy) |
| Dashboard widgets | `modules/widgets.py` | — |
| Network Wi‑Fi | `services/network.py`, `modules/network.py` | NetworkManager, GIR `NM`, `nmcli` |
| Bluetooth | `modules/bluetooth.py` | BlueZ, Fabric Bluetooth, gnome-bluetooth |
| Media player | `modules/player.py`, `services/mpris.py` | `playerctl` GIR, MPRIS players |
| Cava visualizer | `modules/cavalcade.py` | `cava`, FIFO `/tmp/cava.fifo` |
| Mixer | `modules/mixer.py` | Fabric audio / PipeWire |
| Brightness | `services/brightness.py` | `brightnessctl`, `/sys/class/backlight` |
| Metrics / GPU | `modules/metrics.py` | `psutil`, `nvtop -s` for GPU |
| Power profiles | `modules/systemprofiles.py` | `powerprofilesctl` |
| Battery | `modules/upower` | UPower D-Bus |
| Notifications | `modules/notifications.py` | Fabric notifications D-Bus |
| Clipboard history | `modules/cliphist.py` | `cliphist`, `wl-copy`/`wl-paste` watchers |
| Screenshots | `scripts/screenshot.sh` | `hyprshot`, `magick`, `swappy`, `wl-copy` |
| OCR | `scripts/ocr.sh` | `hyprshot`, `tesseract` |
| Screen record | `scripts/screenrecord.sh` | `gpu-screen-recorder` |
| Color picker | `scripts/hyprpicker.sh` | `hyprpicker`, `magick` |
| Game mode | `scripts/gamemode.sh` | `hyprctl` |
| Pomodoro | `scripts/pomodoro.sh` | `notify-send` |
| Caffeine | `scripts/inhibit.py` | `pywayland`, protocol `idle-inhibit` |
| Night mode | `modules/buttons.py` | `hyprsunset` |
| Wallpapers | `modules/wallpapers.py` | `swww`, `matugen`, Pillow |
| Kanban | `modules/kanban.py` | SQLite (stdlib), `wl-copy`, `wtype`/`ydotool` |
| Tmux | `modules/tmux.py` | `tmux`, a terminal emulator |
| Emoji | `modules/emoji.py` | `ijson`, `assets/emoji.json`, `wl-copy` |
| Weather | `modules/weather.py` | `requests`, network (ipinfo / wttr) |
| Pins | `modules/pins.py` | `xdg-open` |
| Power menu | `modules/power.py` | `loginctl`, `systemctl` |
| System tray | `modules/systemtray.py` | **Gray** GObject |
| Updater UI | `modules/updater.py` | `curl`, VTE, git |
| UI debug | `utils/ui_debug.py` | `fabric-cli`, `hyprctl`, `notify-send` |
| Settings GUI | `config/config.py` | GTK, Pillow, `uwsm` to relaunch |

---

## 12. External commands used

These binaries are invoked from Python or shell scripts. Install as many as you need for the features you use.

### Required for a usable shell

| Command | Purpose |
| --- | --- |
| `hyprctl` | Workspaces, clients, reload, game mode, occlusion, debug |
| `fabric-cli` | Keybind IPC (`fabric-cli exec trident '...'`) |
| `python` / venv python | Run `main.py` |
| `notify-send` | Notifications from scripts / caffeine |
| `systemctl` | User scope CPU weight; power actions |
| `pgrep` / `pkill` / `killall` | Process checks (cava, hyprsunset, inhibit, restart) |

### Strongly recommended

| Command | Purpose |
| --- | --- |
| `uwsm` / `uwsm-app` | Launch in systemd user scopes |
| `swww` / `swww-daemon` | Wallpaper |
| `matugen` | Dynamic colors → `config/hypr/colors.conf` + CSS |
| `wl-copy` / `wl-paste` | Clipboard |
| `cliphist` | Clipboard history store/list |
| `playerctl` | MPRIS control |
| `brightnessctl` | Backlight |
| `cava` | Music visualizer |
| `nmcli` | Connect to Wi‑Fi BSSID |
| `powerprofilesctl` | Power profiles |
| `xdg-open` | Open files/URLs (pins, screenshot actions) |

### Toolbox / media extras

| Command | Purpose |
| --- | --- |
| `hyprshot` | Screenshots + OCR capture |
| `swappy` | Annotate screenshot |
| `magick` | Mockup shadows, color swatches (ImageMagick 7) |
| `tesseract` | OCR |
| `hyprpicker` | Color picker |
| `gpu-screen-recorder` | Screen recording |
| `hyprsunset` | Night light |
| `hypridle` / `hyprlock` | Idle / lock |
| `nvtop` | GPU util JSON (`nvtop -s`) |
| `tmux` | Session manager panel |
| `curl` | Updater / remote version |
| `wtype` | Kanban shift+copy paste-into-window |
| `ydotool` | Fallback paste |
| `wlinhibit` | Optional idle inhibit |
| `locale` | Calendar first weekday |
| `loginctl` | Lock / logout |

---

## 13. GObject / GI libraries

| GI namespace | Version | Feature |
| --- | --- | --- |
| `Gtk` | 3.0 | Entire UI |
| `Gdk` / `GdkPixbuf` | 3.0 / 2.0 | Input, images |
| `GLib` / `Gio` / `GObject` | 2.0 | Main loop, files, signals |
| `Pango` | — | Text layout |
| `GtkLayerShell` | 0.1 | Overlay bar/notch windows |
| `NM` | 1.0 | NetworkManager Wi‑Fi |
| `Playerctl` | 2.0 | MPRIS |
| `Gray` | 0.1 | Status notifier tray |
| `Vte` | 2.91 | Updater terminal widget |
| `cairo` (pycairo) | — | Custom drawing |

---

## 14. Verification checklist

```bash
# Compositor
hyprctl version

# Core CLIs
command -v fabric-cli hyprctl swww matugen wl-copy cliphist playerctl \
  brightnessctl cava notify-send hyprshot tesseract nvtop tmux wtype

# Python
python -c "import fabric, gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk; print('fabric+gtk ok')"

# Daemons
pgrep -a swww-daemon
pgrep -a trident

# D-Bus pieces
# NetworkManager, UPower, playerctld / MPRIS players as needed
systemctl --user status 2>/dev/null | head
```

---

## 15. Troubleshooting

| Symptom | Fix |
| --- | --- |
| Transparent bar | Set wallpaper from Dashboard → Wallpapers (regenerates colors) |
| `No module named fabric` | Install `python-fabric-git` or `pip install git+https://github.com/Fabric-Development/fabric.git` |
| `GtkLayerShell` missing | Install `gtk-layer-shell` + GIR package |
| `Gray` missing | Install/build `gray` / `gray-git` — tray will fail without it |
| Wi‑Fi empty | Enable NetworkManager; check `gir1.2-nm-1.0` / `NM` import |
| No media controls | Install `playerctl`; run a MPRIS client; optional browser integration |
| Screenshots fail | `hyprshot` + portal permissions; check `XDG_PICTURES_DIR` |
| OCR empty | Install `tesseract-ocr-eng` (or other language packs) |
| Kanban paste fails | Install `wtype`; ensure focus returns to last window |
| Caffeine fails | `pip install pywayland`; compositor must support `idle-inhibit` |
| GPU metrics N/A | Install `nvtop` |
| Keys do nothing | Source `trident.conf`; ensure `fabric-cli` talks to app name `trident` |
| Double instance | `killall trident` before restart |

Logs:

```bash
tail -F ~/.config/trident/logs/trident-live.log
# or run in a terminal for stderr
python ~/.config/trident/main.py
```

UI element debug: Settings → enable UI Debug Mode → `Super+Ctrl+I` (see [`docs/ui-debug.md`](docs/ui-debug.md)).

---

## 16. Uninstall

```bash
killall trident 2>/dev/null || true
# Remove source/config (destructive)
# rm -rf ~/.config/trident
# Remove generated state (optional)
# rm -f ~/.kanban.json ~/.kanban.json.bak ~/.config/trident/kanban.db
# rm -f ~/.current.wall
# Remove Hyprland source line for trident.conf
# Optional: remove fonts from ~/.local/share/fonts/zed-sans and tabler-icons
```

On Arch, remove packages you no longer need with `pacman -Rns` / your AUR helper (careful not to remove shared Hyprland deps).

---

## Related files

| File | Role |
| --- | --- |
| [`requirements.txt`](requirements.txt) | pip Python deps |
| [`requirements-arch.txt`](requirements-arch.txt) | Arch pacman/AUR list |
| [`requirements-ubuntu.txt`](requirements-ubuntu.txt) | Ubuntu/Debian apt-oriented list |
| [`install.sh`](install.sh) | Safe Arch and Debian-family installer |
| [`config/hypr/trident.conf`](config/hypr/trident.conf) | Hyprland binds + exec |
| [`README.md`](README.md) | Project overview |
| [`docs/ui-debug.md`](docs/ui-debug.md) | UI debug picker |

---

## Maintainer notes

- Keep **system GI packages** and **pip Fabric** on compatible versions; mixing random pip GTK wheels often breaks.  
- Prefer **one** Python for runtime (system *or* venv) and point every `uwsm-app` / keybind at it.  
- After dependency changes, restart with `Super+Alt+B` or `killall trident` + relaunch.
