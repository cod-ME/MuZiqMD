#!/usr/bin/env python3
"""Set MuZiqMD's version everywhere it is written down, from one place.

usage: tools/set_version.py 2.7.0

  VERSION                              2.7.0
  android/AndroidManifest.xml          versionName="2.7.0" versionCode="20700"
                                       (F-Droid reads these from the release tag to find new versions)
  android/java/app/muziqmd/BuildInfo.java
  desktop/pyproject.toml, desktop/muziqmd/__init__.py, desktop/muziqmd/_version.py
  fastlane/metadata/android/en-US/changelogs/20700.txt   (created from CHANGELOG.md if missing)

The version code is major*10000 + minor*100 + patch: 2.7.0 -> 20700, 2.10.3 -> 21003.
Then: commit, tag the commit v2.7.0, and publish the GitHub release with that tag."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def code_for(version):
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not m:
        sys.exit("versions look like 2.7.0 (three numbers)")
    major, minor, patch = (int(x) for x in m.groups())
    if minor > 99 or patch > 99:
        sys.exit("minor and patch numbers go up to 99")
    return major * 10000 + minor * 100 + patch


def sub(path, pattern, repl, count=1):
    full = os.path.join(ROOT, path)
    with open(full, encoding="utf-8") as f:
        text = f.read()
    new, n = re.subn(pattern, repl, text, count=count)
    if n == 0:
        sys.exit("%s: didn't find %r" % (path, pattern))
    with open(full, "w", encoding="utf-8") as f:
        f.write(new)


def changelog_entry(version):
    """The CHANGELOG.md section for this version, as plain short text (F-Droid shows up to 500 characters)."""
    with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
        text = f.read()
    m = re.search(r"^## \[?%s\]?.*?$(.*?)(?=^## |\Z)" % re.escape(version), text, re.S | re.M)
    if not m:
        return None
    lines = []
    for line in m.group(1).strip().splitlines():
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", line.strip())
        line = re.sub(r"`(.+?)`", r"\1", line)
        if not line.startswith("- "):
            continue
        first = re.split(r"(?<=[.!?])\s", line[2:], maxsplit=1)[0]
        lines.append("• " + first.rstrip(".") + ".")
    out = ""
    for line in lines:
        if len(out) + len(line) + 1 > 470:
            out += "More in the release notes."
            break
        out += line + "\n"
    return out.strip() + "\n"


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    v = sys.argv[1].lstrip("v")
    code = code_for(v)
    with open(os.path.join(ROOT, "VERSION"), "w") as f:
        f.write(v + "\n")
    sub("android/AndroidManifest.xml", r'android:versionCode="\d+"', 'android:versionCode="%d"' % code)
    sub("android/AndroidManifest.xml", r'android:versionName="[^"]*"', 'android:versionName="%s"' % v)
    sub("android/java/app/muziqmd/BuildInfo.java", r'VERSION = "[^"]*"', 'VERSION = "%s"' % v)
    sub("desktop/pyproject.toml", r'(?m)^version = "[^"]*"', 'version = "%s"' % v)
    sub("desktop/muziqmd/__init__.py", r'VERSION = "[^"]*"', 'VERSION = "%s"' % v)
    sub("desktop/muziqmd/_version.py", r'VERSION = "[^"]*"', 'VERSION = "%s"' % v)
    cl = os.path.join(ROOT, "fastlane", "metadata", "android", "en-US", "changelogs", "%d.txt" % code)
    if not os.path.exists(cl):
        entry = changelog_entry(v)
        if entry:
            os.makedirs(os.path.dirname(cl), exist_ok=True)
            with open(cl, "w", encoding="utf-8") as f:
                f.write(entry)
            print("wrote", os.path.relpath(cl, ROOT), "(check it reads well: F-Droid shows it as is)")
        else:
            print("note: CHANGELOG.md has no section for", v, "- write", os.path.relpath(cl, ROOT), "yourself")
    print("version %s (Android version code %d) set everywhere" % (v, code))


if __name__ == "__main__":
    main()
