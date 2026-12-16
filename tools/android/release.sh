#!/bin/sh
# Build the release APK the way F-Droid's build server does, so F-Droid's build of the same tag comes
# out byte for byte the same and F-Droid ships your signed APK (reproducible builds).
#
#   tools/android/release.sh            -> dist/MuZiqMD-<version>.apk (signed, upload this to the release)
#                                          dist/MuZiqMD-<version>-unsigned.apk (what F-Droid will build)
#
# Runs in Debian trixie (F-Droid's build server) with OpenJDK 21 and the Android SDK's build-tools
# 34.0.0 and platform 34, in a podman or docker container. The SDK parts are kept in
# ~/.cache/muziqmd-android-sdk between runs. Signs with android/muziqmd-release.p12 (password from
# $MUZIQMD_KEY_PASS, as for android/build.py); the key never leaves this computer.
# At the end it checks what F-Droid checks: your signature, copied onto the unsigned build, verifies.
set -e
cd "$(dirname "$0")/../.."
root="$(pwd)"
ver="$(cat VERSION)"

if command -v podman >/dev/null 2>&1; then run=podman
elif command -v docker >/dev/null 2>&1; then run=docker
else
  echo "Needs podman or docker (Arch: sudo pacman -S podman)."; exit 1
fi
[ -f android/muziqmd-release.p12 ] || [ -n "$MUZIQMD_KEYSTORE" ] || {
  echo "No signing key (android/muziqmd-release.p12). Use the key you signed earlier versions with:"
  echo "a new key means Android won't install the update over the old version."; exit 1; }

sdk="${XDG_CACHE_HOME:-$HOME/.cache}/muziqmd-android-sdk"
mkdir -p "$sdk"
key=""
if [ -n "$MUZIQMD_KEYSTORE" ]; then       # a key kept outside the source folder: mounted read-only
  key="-v $(cd "$(dirname "$MUZIQMD_KEYSTORE")" && pwd):/key:ro -e MUZIQMD_KEYSTORE=/key/$(basename "$MUZIQMD_KEYSTORE")"
fi
echo "• building MuZiqMD $ver for Android in Debian trixie ($run)"
# shellcheck disable=SC2086
$run run --rm -v "$root:/src" -v "$sdk:/sdk" -w /src $key \
  -e ANDROID_HOME=/sdk -e PYTHONUNBUFFERED=1 -e MUZIQMD_KEY_PASS="${MUZIQMD_KEY_PASS:-muziqmd-android}" \
  --user 0 docker.io/library/debian:trixie sh -euc '
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y -qq openjdk-21-jdk-headless python3 python3-cryptography sdkmanager apksigner apksigcopier >/dev/null
    if [ ! -f /sdk/build-tools/34.0.0/lib/d8.jar ] || [ ! -f /sdk/platforms/android-34/android.jar ]; then
      echo "  getting the Android SDK build-tools 34.0.0 and platform 34 (once)"
      yes | sdkmanager --sdk_root=/sdk "build-tools;34.0.0" "platforms;android-34" >/dev/null
    fi
    python3 android/build.py --unsigned
    python3 android/build.py
    ver=$(cat VERSION)
    echo "• checking what F-Droid will check"
    apksigcopier compare "dist/MuZiqMD-$ver.apk" --unsigned "dist/MuZiqMD-$ver-unsigned.apk"
    echo "  ok: your signature copied onto the unsigned build verifies"
    apksigner verify --print-certs "dist/MuZiqMD-$ver.apk" | grep "SHA-256"
    chown -R "$(stat -c %u:%g /src)" dist android/build android/java/app/muziqmd/R.java android/java/app/muziqmd/BuildInfo.java 2>/dev/null || true
  '
echo "✓ dist/MuZiqMD-$ver.apk: upload this to the GitHub release v$ver"
