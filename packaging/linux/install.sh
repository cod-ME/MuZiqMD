#!/bin/sh
# Install MuZiqMD for the current user (no root needed):
#   app      ~/.local/share/muziqmd/app        launchers  ~/.local/bin/muziqmd, muziqmd-tui
#   menu     ~/.local/share/applications       icon       ~/.local/share/icons
# It uses your system's PySide6 / PyAV / numpy / mutagen when they're installed;
# otherwise it offers to create a private Python environment with pip.
#   ./install.sh            install or update
#   ./install.sh --venv     always use a private environment
#   ./install.sh --remove   uninstall (your music, history and settings are kept)
set -e
here="$(cd "$(dirname "$0")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
dest="$data/muziqmd"
bindir="$HOME/.local/bin"

if [ "$1" = "--remove" ]; then
  rm -rf "$dest/app" "$dest/venv" "$bindir/muziqmd" "$bindir/muziqmd-tui" "$bindir/muziqmd-cli" "$data/applications/muziqmd.desktop"
  rm -f "$data"/icons/hicolor/*/apps/muziqmd.png "$data/icons/hicolor/scalable/apps/muziqmd.svg"
  echo "MuZiqMD removed. Your settings and history are still in ${XDG_CONFIG_HOME:-$HOME/.config}/muziqmd"
  exit 0
fi

command -v python3 >/dev/null 2>&1 || { echo "MuZiqMD needs Python 3.10 or newer."; exit 1; }
have_deps() { "$1" -c 'import PySide6.QtWidgets, PySide6.QtMultimedia, av, numpy, mutagen' 2>/dev/null; }

use_venv=""
[ "$1" = "--venv" ] && use_venv=1
if [ -z "$use_venv" ] && ! have_deps python3; then
  echo "MuZiqMD needs PySide6 (with QtMultimedia), PyAV, numpy and mutagen."
  if command -v pacman >/dev/null 2>&1; then
    echo "  Arch:   sudo pacman -S --needed pyside6 python-av python-numpy python-mutagen python-gobject"
  elif command -v apt >/dev/null 2>&1; then
    echo "  Debian/Ubuntu: sudo apt install python3-pyside6.qtwidgets python3-pyside6.qtmultimedia python3-pyside6.qtsvg python3-av python3-numpy python3-mutagen"
  elif command -v dnf >/dev/null 2>&1; then
    echo "  Fedora: sudo dnf install python3-pyside6 python3-av python3-numpy python3-mutagen"
  fi
  printf "Install them now into a private environment with pip instead (~400 MB)? [Y/n] "
  read -r ans || ans=y
  case "$ans" in n*|N*) echo "Install the packages above, then run ./install.sh again."; exit 1 ;; esac
  use_venv=1
fi
if [ -n "$use_venv" ]; then
  echo "Creating $dest/venv …"
  python3 -m venv --system-site-packages "$dest/venv"
  "$dest/venv/bin/pip" install --upgrade -q pip
  "$dest/venv/bin/pip" install -q -r "$here/requirements.txt"
  have_deps "$dest/venv/bin/python3" || { echo "The private environment couldn't be set up."; exit 1; }
fi

mkdir -p "$dest" "$bindir" "$data/applications"
rm -rf "$dest/app"
mkdir -p "$dest/app"
cp -r "$here/muziqmd" "$dest/app/muziqmd"
find "$dest/app" -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
install -m 755 "$here/bin/muziqmd" "$bindir/muziqmd"
rm -f "$bindir/muziqmd-cli"     # (the terminal version's old name)
ln -sf muziqmd "$bindir/muziqmd-tui"
install -m 644 "$here/muziqmd.desktop" "$data/applications/muziqmd.desktop"
for f in "$here"/icons/*.png; do
  s="$(basename "$f" .png)"
  install -Dm644 "$f" "$data/icons/hicolor/${s}x${s}/apps/muziqmd.png"
done
install -Dm644 "$here/icons/muziqmd.svg" "$data/icons/hicolor/scalable/apps/muziqmd.svg"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$data/applications" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q "$data/icons/hicolor" >/dev/null 2>&1 || true
python3 -c 'import gi' 2>/dev/null || echo "Tip: install python-gobject (python3-gi) so media keys, playerctl and waybar can control MuZiqMD."

echo "Installed MuZiqMD."
case ":$PATH:" in
  *":$bindir:"*) echo "Start it from your app launcher, or run: muziqmd   (terminal version: muziqmd-tui --help)" ;;
  *) echo "Start it from your app launcher, or run: $bindir/muziqmd   (add ~/.local/bin to PATH for 'muziqmd' and 'muziqmd-tui')" ;;
esac
echo "Your library, history and settings live in ${XDG_CONFIG_HOME:-$HOME/.config}/muziqmd"
