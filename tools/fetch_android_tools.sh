#!/bin/sh
# Fetch what android/build.py needs into tools/.cache, without the Android SDK:
#   - android.jar (API 34 compile stubs)
#   - dx.jar, compiled here from the official AOSP source (platform/dalvik)
set -e
cache="$(cd "$(dirname "$0")" && pwd)/.cache"
mkdir -p "$cache"
cd "$cache"
unset JAVA_TOOL_OPTIONS _JAVA_OPTIONS

if [ ! -f android.jar ]; then
  echo "Downloading android.jar (API 34)…"
  curl -fL --retry 3 -o android.jar https://raw.githubusercontent.com/Sable/android-platforms/master/android-34/android.jar
fi

if [ ! -f dx.jar ]; then
  echo "Building dx from AOSP source…"
  rm -rf dalvik dxbuild
  git clone -q --depth 1 --branch android-11.0.0_r48 --filter=blob:none --sparse https://github.com/aosp-mirror/platform_dalvik dalvik
  (cd dalvik && git sparse-checkout set dx)
  mkdir dxbuild
  find dalvik/dx/src -name '*.java' | grep -v multidex > dx-srcs.txt
  javac -nowarn -encoding UTF-8 -d dxbuild @dx-srcs.txt 2>&1 | grep -v '^Note:' || true
  printf 'Main-Class: com.android.dx.command.Main\n' > manifest.txt
  (cd dxbuild && jar cfm ../dx.jar ../manifest.txt com)
  rm -rf dalvik dxbuild dx-srcs.txt manifest.txt
fi
echo "Ready: $cache"
