#!/usr/bin/env bash

set -euo pipefail

REPO_URL="https://github.com/Zykairotis/Trident.git"
INSTALL_DIR="${TRIDENT_INSTALL_DIR:-$HOME/.config/trident}"
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
FONT_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/fonts"
TEMP_DIR=""

cleanup() { [ -z "$TEMP_DIR" ] || rm -rf "$TEMP_DIR"; }
trap cleanup EXIT

[ "$(id -u)" -ne 0 ] || { echo "Run as normal user, not root." >&2; exit 1; }

if [ -f "$SCRIPT_DIR/main.py" ] && [ -d "$SCRIPT_DIR/.git" ]; then
    INSTALL_DIR=$SCRIPT_DIR
elif [ ! -d "$INSTALL_DIR/.git" ]; then
    git clone --depth=1 "$REPO_URL" "$INSTALL_DIR"
else
    echo "Using existing checkout: $INSTALL_DIR"
    if [ -n "$(git -C "$INSTALL_DIR" status --porcelain)" ]; then
        echo "Checkout has local changes; skipping update."
    else
        git -C "$INSTALL_DIR" pull --ff-only
    fi
fi

. /etc/os-release

manifest_packages() {
    sed -E 's/[[:space:]]*#.*$//; /^[[:space:]]*$/d' "$1"
}

install_arch() {
    local helper=""
    if command -v paru >/dev/null; then helper=paru
    elif command -v yay >/dev/null; then helper=yay
    else
        echo "Arch needs paru or yay to install official and AUR dependencies." >&2
        echo "Install one, then rerun this script." >&2
        exit 1
    fi
    mapfile -t packages < <(manifest_packages "$INSTALL_DIR/requirements-arch.txt")
    "$helper" -S --needed --noconfirm "${packages[@]}"
}

install_debian() {
    local package missing
    local -a available=() unavailable=()
    sudo apt-get update
    while IFS= read -r package; do
        if apt-cache show "$package" >/dev/null 2>&1; then
            available+=("$package")
        else
            unavailable+=("$package")
        fi
    done < <(manifest_packages "$INSTALL_DIR/requirements-ubuntu.txt")
    ((${#available[@]} == 0)) || sudo apt-get install -y "${available[@]}"
    if ((${#unavailable[@]})); then
        printf 'Unavailable from configured apt repositories: %s\n' "${unavailable[*]}"
        echo "Install missing Hyprland ecosystem tools using distro-supported sources; see install.md."
    fi
}

case "${TRIDENT_SKIP_PACKAGES:-0}:${ID_LIKE:-} $ID" in
    1:*) echo "Skipping system packages by request." ;;
    *:*arch*) install_arch ;;
    *:*debian*|*:*ubuntu*) install_debian ;;
    *)
        echo "Unsupported package manager for $PRETTY_NAME."
        echo "Install dependencies from requirements-arch.txt or requirements-ubuntu.txt, then rerun with TRIDENT_SKIP_PACKAGES=1."
        [ "${TRIDENT_SKIP_PACKAGES:-0}" = 1 ] || exit 1
        ;;
esac

PYTHON=$(command -v python3 || command -v python)
if [[ "${ID_LIKE:-} $ID" != *arch* ]]; then
    "$PYTHON" -m venv --system-site-packages "$INSTALL_DIR/.venv"
    PYTHON="$INSTALL_DIR/.venv/bin/python"
    "$PYTHON" -m pip install --upgrade pip
    "$PYTHON" -m pip install -r "$INSTALL_DIR/requirements.txt"
    "$PYTHON" -m pip install "git+https://github.com/Fabric-Development/fabric.git"
fi

mkdir -p "$FONT_DIR/zed-sans"
if [ ! -f "$FONT_DIR/zed-sans/ZedSans-Regular.ttf" ]; then
    TEMP_DIR=$(mktemp -d)
    curl -fL "https://github.com/zed-industries/zed-fonts/releases/download/1.2.0/zed-sans-1.2.0.zip" -o "$TEMP_DIR/zed-sans.zip"
    unzip -oq "$TEMP_DIR/zed-sans.zip" -d "$FONT_DIR/zed-sans"
fi
cp -R -n "$INSTALL_DIR/assets/fonts/." "$FONT_DIR/"
fc-cache -f
chmod +x "$INSTALL_DIR"/scripts/*.sh "$INSTALL_DIR"/scripts/*.py

"$PYTHON" "$INSTALL_DIR/scripts/configure_hyprland.py" --install-dir "$INSTALL_DIR"
cd "$INSTALL_DIR"
"$PYTHON" -c 'from config.settings_utils import load_bind_vars, start_config; load_bind_vars(); start_config()'

if [ ! -e "$HOME/.current.wall" ]; then
    ln -s "$INSTALL_DIR/assets/wallpapers_example/example-1.jpg" "$HOME/.current.wall"
fi

if ! command -v agent-deck >/dev/null; then
    echo "Optional Agent Deck integration disabled until agent-deck is installed and on PATH."
fi

echo "Installation complete. Restart Trident or log into Hyprland."
