#!/bin/sh
# Build every MuZiqMD release file into dist/:
#   MuZiqMD-<ver>-linux.tar.gz        desktop app (PySide6) + CLI for Linux, with install.sh and PKGBUILD
#   MuZiqMD-<ver>-windows-x64.zip     portable Windows app + CLI (bundled Python and Qt)
#   MuZiqMD-<ver>.apk                 Android app
#   MuZiqMD-<ver>-source.zip          everything needed to rebuild
# Usage: ./build.sh [linux] [windows] [android] [source]   (default: all)
set -e
cd "$(dirname "$0")"
ver="$(cat VERSION)"
what="${*:-linux windows android source}"
mkdir -p dist build
printf 'VERSION = "%s"\n' "$ver" > desktop/muziqmd/_version.py
# the change log goes inside both apps (About → View change log)
cp CHANGELOG.md desktop/muziqmd/CHANGELOG.md
cp CHANGELOG.md ui/CHANGELOG.md
sed -i "s/^version = .*/version = \"$ver\"/" desktop/pyproject.toml

case " $what " in *" linux "*)
  echo "• Linux"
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
;; esac

case " $what " in *" windows "*)
  echo "• Windows"
  python3 tools/windows/build.py desktop/muziqmd "$ver" "dist/MuZiqMD-$ver-windows-x64.zip"
;; esac

case " $what " in *" android "*)
  echo "• Android"
  [ -f tools/.cache/android.jar ] && [ -f tools/.cache/dx.jar ] || sh tools/fetch_android_tools.sh
  python3 android/build.py
;; esac

case " $what " in *" source "*)
  echo "• Source"
  rm -f "dist/MuZiqMD-$ver-source.zip"
  zip -qr "dist/MuZiqMD-$ver-source.zip" . -x 'dist/*' 'build/*' 'tools/.cache/*' '*/__pycache__/*' 'android/build/*' \
      'android/java/app/muziqmd/R.java' '*.pdb' '.git/*' '*.p12' '*.keystore' '*.jks'
  echo "  ✓ dist/MuZiqMD-$ver-source.zip"
;; esac
