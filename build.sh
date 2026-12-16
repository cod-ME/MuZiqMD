#!/bin/sh
# Build every MuZiqMD release file into dist/:
#   MuZiqMD-<ver>-linux.tar.gz        desktop app (PySide6) + CLI for Linux, with install.sh and PKGBUILD
#   MuZiqMD-<ver>-windows-x64.zip     portable Windows app + CLI (bundled Python and Qt)
#   MuZiqMD-<ver>.apk                 Android app
#   MuZiqMD-<ver>-source.zip          everything needed to rebuild
# Usage: ./build.sh [linux] [windows] [android] [source]   (default: all)
#
# What each part needs (Arch package names; it tells you if something's missing):
#   linux     pyside6
#   windows   zig python-pip python-pefile python-zstandard
#   android   jdk21-openjdk python-cryptography, and the Android SDK's build-tools 34.0.0 and platform 34
#             (see android/build.py); without them git and curl, to fetch stand-ins. For a release that
#             F-Droid reproduces exactly: tools/android/release.sh (podman or docker)
#   source    zip
# With no arguments, a part whose tools are missing is skipped (and said so); named parts must build.
set -e
cd "$(dirname "$0")"
ver="$(cat VERSION)"
what="${*:-linux windows android source}"
asked="$*"
skipped=""

# needs PART: 0 if this computer can build PART; otherwise says what's missing
needs() {
  miss=""
  case "$1" in
    linux)   python3 -c "import PySide6" 2>/dev/null || miss=" pyside6" ;;
    windows) out="$(python3 tools/windows/build.py --check)" || { echo "  $out"; return 1; } ;;
    android)
      command -v javac >/dev/null 2>&1 || miss="$miss jdk-openjdk"
      python3 -c "import cryptography" 2>/dev/null || miss="$miss python-cryptography"
      if ! python3 android/build.py --have-tools; then
        command -v git >/dev/null 2>&1 || miss="$miss git"
        command -v curl >/dev/null 2>&1 || miss="$miss curl"
      fi ;;
    source)  command -v zip >/dev/null 2>&1 || miss=" zip" ;;
  esac
  [ -z "$miss" ] && return 0
  echo "  needs:$miss   (Arch: sudo pacman -S --needed$miss)"
  return 1
}

# start PART: prints the heading; 0 to build it, 1 to skip it (only when you didn't name it)
start() {
  echo "• $2"
  needs "$1" && return 0
  if [ -n "$asked" ]; then exit 1; fi
  echo "  skipped"
  skipped="$skipped $2"
  return 1
}
mkdir -p dist build
printf 'VERSION = "%s"\n' "$ver" > desktop/muziqmd/_version.py
# the change log goes inside both apps (About → View change log)
cp CHANGELOG.md desktop/muziqmd/CHANGELOG.md
cp CHANGELOG.md ui/CHANGELOG.md
sed -i "s/^version = .*/version = \"$ver\"/" desktop/pyproject.toml

case " $what " in *" linux "*) if start linux Linux; then
  rm -rf build/icons "build/MuZiqMD-$ver"
  python3 tools/desktop_icons.py build/icons
  out="build/MuZiqMD-$ver"
  mkdir -p "$out/bin"
  cp -r desktop/muziqmd "$out/muziqmd"
  find "$out" -name '__pycache__' -prune -exec rm -rf {} +
  cp packaging/linux/muziqmd "$out/bin/muziqmd"
  cp packaging/linux/install.sh packaging/linux/muziqmd.desktop packaging/linux/requirements.txt LICENSE README.md THIRD_PARTY_NOTICES.md "$out/"
  sed "s/@VER@/$ver/g" packaging/linux/PKGBUILD > "$out/PKGBUILD"
  cp -r build/icons "$out/icons"
  chmod +x "$out/install.sh" "$out/bin/muziqmd"
  tar -C build -czf "dist/MuZiqMD-$ver-linux.tar.gz" "MuZiqMD-$ver"
  sed "s/@VER@/$ver/g" packaging/linux/PKGBUILD > dist/PKGBUILD
  echo "  ✓ dist/MuZiqMD-$ver-linux.tar.gz"
fi ;; esac

case " $what " in *" windows "*) if start windows Windows; then
  python3 tools/windows/build.py desktop/muziqmd "$ver" "dist/MuZiqMD-$ver-windows-x64.zip"
fi ;; esac

case " $what " in *" android "*) if start android Android; then
  python3 android/build.py --have-tools || sh tools/fetch_android_tools.sh
  python3 android/build.py
fi ;; esac

case " $what " in *" source "*) if start source Source; then
  rm -f "dist/MuZiqMD-$ver-source.zip"
  zip -qr "dist/MuZiqMD-$ver-source.zip" . -x 'dist/*' 'build/*' 'tools/.cache/*' '*/__pycache__/*' 'android/build/*' \
      'android/java/app/muziqmd/R.java' '*.pdb' '.git/*' '*.p12' '*.keystore' '*.jks'
  echo "  ✓ dist/MuZiqMD-$ver-source.zip"
fi ;; esac

if [ -n "$skipped" ]; then
  echo
  echo "Not built (tools missing, see above):$skipped. Install them and run ./build.sh again, or build parts: ./build.sh linux android"
fi
