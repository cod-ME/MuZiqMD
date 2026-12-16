#!/usr/bin/env python3
"""Build MuZiqMD.apk without Gradle.

usage: android/build.py              signed with android/muziqmd-release.p12 -> dist/MuZiqMD-<version>.apk
       android/build.py --unsigned   not signed (what F-Droid builds) -> dist/MuZiqMD-<version>-unsigned.apk
       android/build.py --have-tools exit status 0 if the SDK parts (or the fetched ones) are here

The release toolchain is pinned, so that F-Droid's build of the same source is byte for byte the APK
you publish (reproducible builds: F-Droid then ships your APK, signed by you):
  JDK 21 (javac)                           Debian's openjdk-21, which F-Droid's build server uses
  Android SDK build-tools 34.0.0 (d8)      $ANDROID_HOME/build-tools/34.0.0
  Android SDK platform 34 (android.jar)    $ANDROID_HOME/platforms/android-34
(The APK's files are stored uncompressed, so which zlib Python has doesn't matter.)
Get the SDK parts with F-Droid's sdkmanager (pip install sdkmanager):
  ANDROID_HOME=~/android-sdk sdkmanager "build-tools;34.0.0" "platforms;android-34"
Or build in the same Debian as F-Droid: tools/android/release.sh (needs podman or docker).

Without an SDK, tools/fetch_android_tools.sh gets android.jar and builds the old dx dexer from source:
that APK works the same, but its classes.dex differs from F-Droid's build.
Signing needs Python's `cryptography`.
"""
import glob
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from tools.apk import arsc, axml, apkzip, classfile  # noqa: E402

CACHE = os.path.join(ROOT, "tools", ".cache")
BUILD = os.path.join(HERE, "build")
KEYSTORE = os.environ.get("MUZIQMD_KEYSTORE", os.path.join(HERE, "muziqmd-release.p12"))
KEYPASS = os.environ.get("MUZIQMD_KEY_PASS", "muziqmd-android")
VERSION = open(os.path.join(ROOT, "VERSION")).read().strip()
BUILD_TOOLS = "34.0.0"      # pinned: see above
PLATFORM = "android-34"
JDK = 21
notes = []                  # where this build differs from F-Droid's


def run(cmd, **kw):
    env = dict(os.environ)
    env.pop("JAVA_TOOL_OPTIONS", None)
    env.pop("_JAVA_OPTIONS", None)
    env["SOURCE_DATE_EPOCH"] = "0"
    subprocess.run(cmd, check=True, env=env, **kw)


def sdk():
    for v in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(v) and os.path.isdir(os.environ[v]):
            return os.environ[v]
    for d in (os.path.expanduser("~/Android/Sdk"), os.path.expanduser("~/android-sdk"), os.path.join(CACHE, "sdk")):
        if os.path.isdir(d):
            return d
    return None


def find_android_jar():
    s = sdk()
    if s and os.path.isfile(os.path.join(s, "platforms", PLATFORM, "android.jar")):
        return os.path.join(s, "platforms", PLATFORM, "android.jar")
    jar = os.path.join(CACHE, "android.jar")
    if os.path.isfile(jar):
        return jar          # the same API stubs (only used to compile against)
    sys.exit("No android.jar: install the SDK platform (see the top of android/build.py) "
             "or run tools/fetch_android_tools.sh")


def find_d8():
    """The pinned d8 if it's there; else another d8, or dx (noted: not what F-Droid builds with)."""
    s = sdk()
    if s:
        pinned = os.path.join(s, "build-tools", BUILD_TOOLS, "lib", "d8.jar")
        if os.path.isfile(pinned):
            return ["java", "-cp", pinned, "com.android.tools.r8.D8"], True, "d8 " + BUILD_TOOLS
        tools = sorted(glob.glob(os.path.join(s, "build-tools", "*", "lib", "d8.jar")))
        if tools:
            ver = tools[-1].split(os.sep)[-3]
            notes.append("d8 from build-tools %s (F-Droid uses %s)" % (ver, BUILD_TOOLS))
            return ["java", "-cp", tools[-1], "com.android.tools.r8.D8"], True, "d8 " + ver
    dx = os.path.join(CACHE, "dx.jar")
    if not os.path.isfile(dx):
        sys.exit("No dexer: install build-tools %s (see the top of android/build.py) or run tools/fetch_android_tools.sh"
                 % BUILD_TOOLS)
    notes.append("dx instead of d8 %s" % BUILD_TOOLS)
    return ["java", "-jar", dx, "--dex", "--min-sdk-version=24"], False, "dx (AOSP source)"


def javac_major():
    env = dict(os.environ)
    env.pop("JAVA_TOOL_OPTIONS", None)
    env.pop("_JAVA_OPTIONS", None)
    out = subprocess.run(["javac", "-version"], capture_output=True, text=True, env=env)
    m = re.search(r"javac (\d+)", out.stdout + out.stderr)
    return int(m.group(1)) if m else 0


def version_code(v):
    major, minor, patch = (int(x) for x in (v.split(".") + ["0", "0"])[:3])
    return major * 10000 + minor * 100 + patch


def have_tools():
    """Is there an android.jar and a dexer (the pinned SDK ones, or the fetched ones)?"""
    s = sdk()
    if s and os.path.isfile(os.path.join(s, "platforms", PLATFORM, "android.jar")) and \
            glob.glob(os.path.join(s, "build-tools", "*", "lib", "d8.jar")):
        return True
    return os.path.isfile(os.path.join(CACHE, "android.jar")) and os.path.isfile(os.path.join(CACHE, "dx.jar"))


def main():
    if "--have-tools" in sys.argv[1:]:
        sys.exit(0 if have_tools() else 1)
    unsigned = "--unsigned" in sys.argv[1:]
    android_jar = find_android_jar()
    manifest = open(os.path.join(HERE, "AndroidManifest.xml")).read()
    code = version_code(VERSION)
    if ('android:versionName="%s"' % VERSION) not in manifest or ('android:versionCode="%d"' % code) not in manifest:
        sys.exit("AndroidManifest.xml doesn't say version %s (code %d): run tools/set_version.py %s" % (VERSION, code, VERSION))
    jv = javac_major()
    if jv != JDK:
        notes.append("javac %s (F-Droid uses JDK %d)" % (jv or "?", JDK))
    shutil.rmtree(BUILD, ignore_errors=True)
    classes = os.path.join(BUILD, "classes")
    os.makedirs(classes)

    # Keep BuildInfo in step with VERSION.
    with open(os.path.join(HERE, "java", "app", "muziqmd", "BuildInfo.java"), "w") as f:
        f.write('package app.muziqmd;\n\nfinal class BuildInfo {\n    static final String VERSION = "%s";\n}\n' % VERSION)

    print("• resources")
    import re
    res = arsc.ResTable("app.muziqmd")
    res.add("drawable", "ic_launcher_fg", "res/drawable-xxxhdpi-v4/ic_launcher_fg.png", "xxxhdpi", 4)
    res.add("drawable", "ic_launcher_bg", "res/drawable-xxxhdpi-v4/ic_launcher_bg.png", "xxxhdpi", 4)
    res.add("drawable", "ic_launcher_mono", "res/drawable-xxxhdpi-v4/ic_launcher_mono.png", "xxxhdpi", 4)
    res.add("mipmap", "ic_launcher", "res/mipmap-xxxhdpi-v4/ic_launcher.png", "xxxhdpi", 4)
    res.add("mipmap", "ic_launcher", "res/mipmap-anydpi-v26/ic_launcher.xml", "anydpi", 26)
    # XML resources: widget layout, widget info, vector icons and backgrounds
    xml_res = []
    for kind in ("drawable", "layout", "xml"):
        for f in sorted(glob.glob(os.path.join(HERE, "res", kind, "*.xml"))):
            name = os.path.basename(f)[:-4]
            apk_path = "res/%s/%s.xml" % (kind, name)
            res.add(kind, name, apk_path)
            xml_res.append((apk_path, open(f).read()))
            for i in re.findall(r'@\+id/(\w+)', xml_res[-1][1]):
                res.add_id(i)
    # R.java with the ids above, so Java code can name its resources
    groups = {}
    for t, n, *_ in res.entries:
        groups.setdefault(t, [])
        if n not in groups[t]:
            groups[t].append(n)
    lines = ["package app.muziqmd;", "", "/** Generated by build.py. */", "final class R {"]
    for t, names in groups.items():
        lines.append("    static final class %s {" % t)
        lines += ["        static final int %s = 0x%08x;" % (n, res.res_id("@%s/%s" % (t, n))) for n in names]
        lines.append("    }")
    lines.append("}")
    with open(os.path.join(HERE, "java", "app", "muziqmd", "R.java"), "w") as f:
        f.write("\n".join(lines) + "\n")

    print("• compiling Java")
    srcs = sorted(glob.glob(os.path.join(HERE, "java", "**", "*.java"), recursive=True))
    run(["javac", "-nowarn", "-Xlint:-options", "-encoding", "UTF-8", "-source", "8", "-target", "8",
         "-bootclasspath", android_jar, "-d", classes] + srcs)

    # javac 21's MethodParameters attributes stop d8 34.0.0 (see tools/apk/classfile.py): left out here
    for f in sorted(glob.glob(os.path.join(classes, "**", "*.class"), recursive=True)):
        classfile.strip_file(f)

    print("• dexing")
    d8, is_d8, dexer = find_d8()
    dex_out = os.path.join(BUILD, "dex")
    os.makedirs(dex_out)
    if is_d8:
        run(d8 + ["--release", "--min-api", "24", "--lib", android_jar, "--output", dex_out] +
            sorted(glob.glob(os.path.join(classes, "**", "*.class"), recursive=True)))
    else:
        run(d8 + ["--output=" + os.path.join(dex_out, "classes.dex"), classes])

    adaptive = ('<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">'
                '<background android:drawable="@drawable/ic_launcher_bg"/>'
                '<foreground android:drawable="@drawable/ic_launcher_fg"/>'
                '<monochrome android:drawable="@drawable/ic_launcher_mono"/></adaptive-icon>')
    rd = lambda n: open(os.path.join(HERE, "res", n), "rb").read()

    entries = [
        ("AndroidManifest.xml", axml.encode(manifest, res.res_id), False),
        ("classes.dex", open(os.path.join(dex_out, "classes.dex"), "rb").read(), False),
        ("resources.arsc", res.build(), True),
        ("res/drawable-xxxhdpi-v4/ic_launcher_fg.png", rd("ic_launcher_fg.png"), True),
        ("res/drawable-xxxhdpi-v4/ic_launcher_bg.png", rd("ic_launcher_bg.png"), True),
        ("res/drawable-xxxhdpi-v4/ic_launcher_mono.png", rd("ic_launcher_mono.png"), True),
        ("res/mipmap-xxxhdpi-v4/ic_launcher.png", rd("ic_launcher.png"), True),
        ("res/mipmap-anydpi-v26/ic_launcher.xml", axml.encode(adaptive, res.res_id), False),
    ]
    entries += [(path, axml.encode(text, res.res_id), False) for path, text in xml_res]
    ui = os.path.join(ROOT, "ui")
    for dirpath, _, files in sorted(os.walk(ui)):
        if dirpath == ui:
            # the change log pop-up reads ui/CHANGELOG.md: always the top-level one, never a leftover copy
            # in ui/ (it's gitignored, so a clean checkout such as F-Droid's has none)
            files = set(files) | {"CHANGELOG.md"}
        for n in sorted(files):
            full = os.path.join(dirpath, n)
            rel = os.path.relpath(full, ui).replace(os.sep, "/")
            if rel == "CHANGELOG.md":
                full = os.path.join(ROOT, "CHANGELOG.md")
            entries.append(("assets/ui/" + rel, open(full, "rb").read(), n.endswith((".woff2", ".png"))))

    zipped = apkzip.build_zip(entries)
    os.makedirs(os.path.join(ROOT, "dist"), exist_ok=True)
    toolchain = "javac %s, %s, %s" % (jv, dexer, os.path.basename(os.path.dirname(android_jar)) if "platforms" in android_jar
                                      else "android.jar (cached)")
    if unsigned:
        out = os.path.join(ROOT, "dist", "MuZiqMD-%s-unsigned.apk" % VERSION)
        with open(out, "wb") as f:
            f.write(zipped)
        print("✓ %s (%.1f MB, unsigned)\n  built with %s" % (out, len(zipped) / 1048576, toolchain))
        for n in notes:
            print("  note: " + n)
        return
    print("• signing")
    if not os.path.isfile(KEYSTORE):
        print("  creating signing key", KEYSTORE)
        run(["keytool", "-genkeypair", "-keystore", KEYSTORE, "-storetype", "PKCS12", "-alias", "muziqmd",
             "-keyalg", "RSA", "-keysize", "3072", "-validity", "12000", "-dname", "CN=MuZiqMD, O=tfult",
             "-storepass", KEYPASS, "-keypass", KEYPASS])
    apk = apkzip.sign_v2(zipped, KEYSTORE, KEYPASS)
    out = os.path.join(ROOT, "dist", "MuZiqMD-%s.apk" % VERSION)
    with open(out, "wb") as f:
        f.write(apk)
    print("✓ %s (%.1f MB)\n  built with %s" % (out, len(apk) / 1048576, toolchain))
    if notes:
        print("  This APK works, but F-Droid's build of this version won't match it byte for byte (" + "; ".join(notes)
              + "). For a release F-Droid should ship as yours, build with tools/android/release.sh.")


if __name__ == "__main__":
    main()
