"""Build the portable Windows (x64) version of MuZiqMD from Linux. The folder it makes is plain files:
  MuZiqMD.exe, MuZiqMD-TUI.exe   Python itself under MuZiqMD's name (host.c), linked to python312.dll
  python312.dll and the DLLs it needs, Lib/ and DLLs/   CPython 3.12 (conda-forge)
  Lib/site-packages/   PySide6, PyAV, numpy, mutagen wheels and the muziqmd package, unpacked
There is one process (no launcher starting another program), no archive inside the zip, and no other
program in it: virus scanners can look at every file, and the build stops if that ever changes.
usage: build.py APP_PACKAGE_DIR VERSION OUT_ZIP
       build.py --check        (are the tools it needs here? exit status 0 = yes)

Needs: zig (the `zig` command, or the `ziglang` Python package), and the Python packages pip, pefile and zstandard.
  Arch:    sudo pacman -S --needed zig python-pip python-pefile python-zstandard
  Others:  zig from your package manager or ziglang.org, and pip install pefile zstandard (in a virtual environment)
MUZIQMD_ZIG=/path/to/zig picks a particular zig."""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(os.environ.get("MUZIQMD_BUILD", "/tmp"), "muziqmd-winbuild")
WHEELS = ["PySide6-Essentials==6.12.1", "PySide6-Addons==6.12.1", "shiboken6==6.12.1", "av", "numpy", "mutagen",
          # terminal UI (curses) and auto-volume (other apps' sound levels)
          "windows-curses", "pycaw", "comtypes", "psutil"]
QT_KEEP = {"QtCore", "QtGui", "QtWidgets", "QtSvg", "QtNetwork", "QtMultimedia"}
PLUGINS_KEEP = {"platforms": ["qwindows.dll"], "styles": None, "imageformats": ["qjpeg.dll", "qwebp.dll", "qsvg.dll",
                "qico.dll", "qgif.dll"], "iconengines": None, "multimedia": None, "tls": None}
SYSTEM_DLLS = {"kernel32.dll", "user32.dll", "gdi32.dll", "advapi32.dll", "shell32.dll", "ole32.dll", "oleaut32.dll",
               "ws2_32.dll", "winmm.dll", "version.dll", "shlwapi.dll", "comdlg32.dll", "imm32.dll", "dwmapi.dll",
               "uxtheme.dll", "netapi32.dll", "userenv.dll", "crypt32.dll", "secur32.dll", "bcrypt.dll", "ncrypt.dll",
               "dnsapi.dll", "iphlpapi.dll", "mpr.dll", "setupapi.dll", "authz.dll", "d3d9.dll", "d3d11.dll",
               "d3d12.dll", "dxgi.dll", "dwrite.dll", "d2d1.dll", "opengl32.dll", "mf.dll", "mfplat.dll",
               "mfreadwrite.dll", "mfuuid.dll", "strmiids.dll", "wmcodecdspuuid.dll", "propsys.dll", "ksuser.dll",
               "avrt.dll", "mmdevapi.dll", "msvcrt.dll", "ntdll.dll", "shcore.dll", "wtsapi32.dll", "rpcrt4.dll",
               "comctl32.dll", "dbghelp.dll", "psapi.dll", "wininet.dll", "winhttp.dll", "normaliz.dll", "cfgmgr32.dll",
               "hid.dll", "powrprof.dll", "dcomp.dll", "d3dcompiler_47.dll", "bluetoothapis.dll", "wlanapi.dll",
               "evr.dll", "mfcore.dll", "dxva2.dll", "mscms.dll", "credui.dll", "runtimeobject.dll", "synchronization.dll",
               "api-ms-win-core-synch-l1-2-0.dll", "winspool.drv", "dsound.dll", "msimg32.dll", "usp10.dll",
               "zlib1.dll", "avicap32.dll", "pdh.dll", "icuuc.dll", "uiautomationcore.dll"}


ARCH_PKG = {"zig": "zig", "pip": "python-pip", "pefile": "python-pefile", "zstandard": "python-zstandard"}


def find_zig():
    """The zig to cross-compile the launchers with: $MUZIQMD_ZIG, a `zig` command, or Python's ziglang package."""
    if os.environ.get("MUZIQMD_ZIG"):
        return [os.environ["MUZIQMD_ZIG"]]
    if shutil.which("zig"):
        return [shutil.which("zig")]
    if importlib.util.find_spec("ziglang"):
        return [sys.executable, "-m", "ziglang"]
    return None


def missing():
    """What this build needs and this computer doesn't have."""
    out = []
    if not find_zig():
        out.append("zig")
    for mod in ("pip", "pefile", "zstandard"):
        if not importlib.util.find_spec(mod):
            out.append(mod)
    return out


def explain(miss):
    return ("needs " + ", ".join(miss) + ". On Arch: sudo pacman -S --needed " + " ".join(ARCH_PKG[m] for m in miss)
            + "   (elsewhere: zig from your package manager or ziglang.org; pip install pefile zstandard)")


def run(*cmd, **kw):
    print("  $", " ".join(cmd[:6]), "…" if len(cmd) > 6 else "")
    subprocess.run(cmd, check=True, **kw)


def imports(path):
    try:
        pe = pefile.PE(path, fast_load=True)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                                               pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
    except pefile.PEFormatError:
        return []
    out = [e.dll.decode().lower() for e in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])]
    out += [e.dll.decode().lower() for e in getattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT", [])]
    return out


def trim_pyside(sp):
    pys = os.path.join(sp, "PySide6")
    roots = [os.path.join(pys, m + ".pyd") for m in QT_KEEP]
    plug = os.path.join(pys, "plugins")
    for d in os.listdir(plug):
        keep = PLUGINS_KEEP.get(d, False)
        full = os.path.join(plug, d)
        if keep is False:
            shutil.rmtree(full)
            continue
        for f in os.listdir(full):
            if keep is not None and f not in keep:
                os.remove(os.path.join(full, f))
            else:
                roots.append(os.path.join(full, f))
    roots.append(os.path.join(sp, "shiboken6", "Shiboken.pyd"))
    # every DLL that can be found in PySide6/ or the runtime folder, by lower-case name
    have = {}
    for base in (pys, os.path.join(sp, "shiboken6"), os.path.dirname(os.path.dirname(sp))):
        for f in os.listdir(base):
            if f.lower().endswith(".dll"):
                have.setdefault(f.lower(), os.path.join(base, f))
    need, todo = set(), list(roots)
    missing = set()
    while todo:
        p = todo.pop()
        for dll in imports(p):
            if dll in need or dll.startswith(("api-ms-win", "ext-ms-")) or dll in SYSTEM_DLLS:
                continue
            if dll in have:
                need.add(dll)
                todo.append(have[dll])
            else:
                missing.add(dll)
    keep_names = {os.path.basename(r).lower() for r in roots} | need
    removed = 0
    for f in os.listdir(pys):
        full = os.path.join(pys, f)
        low = f.lower()
        if os.path.isdir(full):
            if f in ("plugins", "__pycache__"):
                continue
            shutil.rmtree(full)
            removed += 1
        elif low.endswith((".dll", ".pyd", ".exe")):
            if low not in keep_names:
                os.remove(full)
                removed += 1
        elif low.endswith(".pyi"):
            os.remove(full)
    print("  kept Qt DLLs:", sorted(n for n in need if n.startswith("qt6")))
    print("  removed %d unused PySide6 files" % removed)
    unresolved = sorted(m for m in missing if not m.startswith(("vcruntime", "msvcp", "python3")))
    if unresolved:
        print("  note: DLLs assumed to come with Windows:", unresolved)
    return need


def check_all(runtime):
    """Every DLL/PYD in the bundle must find its imports in the bundle or in Windows itself."""
    have = set()
    for root, _, files in os.walk(runtime):
        for f in files:
            if f.lower().endswith((".dll", ".pyd")):
                have.add(f.lower())
    problems = {}
    for root, _, files in os.walk(runtime):
        for f in files:
            if not f.lower().endswith((".dll", ".pyd", ".exe")):
                continue
            for dll in imports(os.path.join(root, f)):
                if dll in have or dll in SYSTEM_DLLS or dll.startswith(("api-ms-win", "ext-ms-")):
                    continue
                problems.setdefault(dll, []).append(os.path.relpath(os.path.join(root, f), runtime))
    return problems


# Files a Windows package never needs: build headers and import libraries, type stubs, tests.
JUNK_EXT = (".h", ".lib", ".a", ".pyi", ".pxd", ".pdb", ".cmake", ".pc")
JUNK_DIRS = ("tests", "test", "include", "libs", "pkgconfig")
# What may not be in the package: archives a scanner can't look inside, and programs other than ours.
ARCHIVE_EXT = (".zip", ".gz", ".tgz", ".zst", ".conda", ".whl", ".egg", ".7z", ".tar", ".bz2", ".xz", ".lzma",
               ".cab", ".rar", ".npz", ".jar", ".msi")
OUR_EXES = {"MuZiqMD.exe", "MuZiqMD-TUI.exe"}


def trim(stage):
    removed = 0
    for root, dirs, files in os.walk(stage, topdown=True):
        rel = os.path.relpath(root, stage).replace(os.sep, "/")
        for d in list(dirs):
            # tests and build headers anywhere in the libraries; Python's own launcher copies for venvs
            if (d in JUNK_DIRS and rel != ".") or (rel == "Lib/venv" and d == "scripts"):
                shutil.rmtree(os.path.join(root, d))
                dirs.remove(d)
                removed += 1
        for f in files:
            low = f.lower()
            # (and scripts: Python's ctypes carries a macOS helper .bat)
            if low.endswith(JUNK_EXT) or low.endswith((".pkl.gz", ".npy", ".bat", ".cmd", ".ps1", ".vbs")):
                os.remove(os.path.join(root, f))
                removed += 1
    for d in ("include", "libs", "Scripts", "Tools", "conda-meta", "etc", "share", "Library"):
        if os.path.isdir(os.path.join(stage, d)):
            shutil.rmtree(os.path.join(stage, d))
            removed += 1
    print("  removed %d files and folders the app doesn't use" % removed)


def inspectable(stage):
    """Everything a scanner might worry about, as a list (empty = fine)."""
    bad = []
    for root, _, files in os.walk(stage):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), stage).replace(os.sep, "/")
            low = f.lower()
            if low.endswith(ARCHIVE_EXT) or f.startswith("."):
                bad.append("archive or hidden file: " + rel)
            elif low.endswith((".exe", ".com", ".scr", ".bat", ".cmd", ".ps1", ".vbs", ".msi")) and rel not in OUR_EXES:
                bad.append("program: " + rel)
    return bad


def version_rc(version, cli=False):
    """launcher.rc with this version in it, in WORK (for the terminal player: its own name)."""
    nums = [int(x) for x in re.findall(r"\d+", version)[:3]] + [0, 0, 0]
    with open(os.path.join(HERE, "launcher.rc"), encoding="utf-8") as f:
        rc = f.read()
    rc = re.sub(r"#define MUZ_VERSION_NUM .*", "#define MUZ_VERSION_NUM %d,%d,%d,0" % tuple(nums[:3]), rc)
    rc = re.sub(r'#define MUZ_VERSION_STR .*', '#define MUZ_VERSION_STR "%s"' % version, rc)
    for name in ("muziqmd.ico", "app.manifest"):      # next to it (the resource compiler wants them there)
        shutil.copy2(os.path.join(HERE, name), os.path.join(WORK, name))
    out = os.path.join(WORK, "launcher-cli.rc" if cli else "launcher.rc")
    with open(out, "w", encoding="utf-8") as f:
        f.write(("#define MUZIQMD_CLI 1\n" if cli else "") + rc)
    return out


def main(app_pkg, version, out_zip):
    miss = missing()
    if miss:           # say so now, not after downloading Python and Qt
        sys.exit("Windows build " + explain(miss))
    global pefile
    import pefile
    sys.path.insert(0, HERE)
    import fetch_python
    os.makedirs(WORK, exist_ok=True)
    stage = os.path.join(WORK, "MuZiqMD")
    shutil.rmtree(stage, ignore_errors=True)
    print("• Python runtime")
    # (the downloads are kept in WORK/.conda-cache, outside the folder that gets zipped)
    fetch_python.main(stage, cache=os.path.join(WORK, ".conda-cache"))
    for f in ("python.exe", "pythonw.exe"):
        os.remove(os.path.join(stage, f))       # MuZiqMD.exe and MuZiqMD-TUI.exe are the Python here
    sp = os.path.join(stage, "Lib", "site-packages")
    print("• wheels")
    wheels = os.path.join(WORK, "wheels")
    os.makedirs(wheels, exist_ok=True)
    run(sys.executable, "-m", "pip", "download", "-q", "--only-binary=:all:", "--platform", "win_amd64", "--python-version",
        "3.12", "--implementation", "cp", "-d", wheels, *WHEELS)
    # only the newest wheel of each package (an older one left from an earlier build would be unpacked
    # on top: two copies of PyAV's libraries, 30 MB more)
    best = {}
    for w in os.listdir(wheels):
        if not w.endswith(".whl"):
            continue
        name, ver = w.split("-")[:2]
        v = tuple(int(x) if x.isdigit() else 0 for x in ver.split("."))
        k = name.lower().replace("_", "-")
        if k not in best or v > best[k][0]:
            if k in best:
                os.remove(os.path.join(wheels, best[k][1]))
            best[k] = (v, w)
        else:
            os.remove(os.path.join(wheels, w))
    for _, w in sorted(best.values(), key=lambda x: x[1]):
        zipfile.ZipFile(os.path.join(wheels, w)).extractall(sp)
    print("• trimming Qt to what MuZiqMD uses")
    trim_pyside(sp)
    print("• app")
    shutil.copytree(app_pkg, os.path.join(sp, "muziqmd"), ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"))
    with open(os.path.join(sp, "muziqmd", "_version.py"), "w") as f:
        f.write('VERSION = "%s"\n' % version)
    print("• trimming")
    trim(stage)
    print("• MuZiqMD.exe and MuZiqMD-TUI.exe")
    dll = next(f for f in os.listdir(stage) if re.fullmatch(r"python3\d+\.dll", f, re.I))
    implib = os.path.join(WORK, "implib")
    os.makedirs(implib, exist_ok=True)
    with open(os.path.join(implib, "python.def"), "w") as f:
        f.write("LIBRARY %s\nEXPORTS\nPy_Main\n" % dll)
    run(*find_zig(), "dlltool", "-m", "i386:x86-64", "-d", os.path.join(implib, "python.def"),
        "-l", os.path.join(implib, "libpython.a"))
    cc = find_zig() + ["cc", "-target", "x86_64-windows-gnu", "-O2", "-s", "-municode", os.path.join(HERE, "host.c")]
    link = ["-L" + implib, "-lpython", "-lshell32", "-luser32"]
    run(*cc, version_rc(version), "-Wl,--subsystem,windows", *link, "-o", os.path.join(stage, "MuZiqMD.exe"), cwd=WORK)
    run(*cc, "-DMUZIQMD_CLI", version_rc(version, cli=True), *link, "-o", os.path.join(stage, "MuZiqMD-TUI.exe"), cwd=WORK)
    for d in (stage, WORK, HERE):
        for f in os.listdir(d):
            if f.endswith(".pdb"):
                os.remove(os.path.join(d, f))
    with open(os.path.join(stage, "README.txt"), "w", newline="\r\n") as f:
        f.write(README.replace("{version}", version))
    # the licence (GPL-3.0) and the licences of what's bundled
    top = os.path.normpath(os.path.join(HERE, "..", ".."))
    for name, dest in (("LICENSE", "LICENSE.txt"), ("THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.txt")):
        src = os.path.join(top, name)
        if os.path.isfile(src):
            with open(src, encoding="utf-8") as f, open(os.path.join(stage, dest), "w", encoding="utf-8", newline="\r\n") as o:
                o.write(f.read())
    print("• checking every DLL can be found")
    problems = check_all(stage)
    for dll_name, users in sorted(problems.items()):
        print("  unresolved %s (used by %s)" % (dll_name, ", ".join(users[:3])))
    print("• checking there's nothing a virus scanner can't look into")
    bad = inspectable(stage)
    if bad:
        sys.exit("Windows build: the package would hold\n  " + "\n  ".join(bad[:20]))
    print("• zip")
    if os.path.exists(out_zip):
        os.remove(out_zip)
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for root, dirs, files in os.walk(stage):
            dirs.sort()
            for f in sorted(files):
                full = os.path.join(root, f)
                z.write(full, os.path.relpath(full, os.path.dirname(stage)))
    print("  %s (%.1f MB)" % (out_zip, os.path.getsize(out_zip) / 1e6))
    return problems


README = """MuZiqMD {version} for Windows (64-bit)
Author: CodME

Getting started
  1. Unzip this folder anywhere (for example Documents or C:\\Programs).
  2. Double-click MuZiqMD.exe. Windows may warn about an unknown publisher the
     first time: choose "More info" -> "Run anyway".
  3. In Settings -> Library, add the folder where your music lives.

Keep everything in this folder together: the Lib and DLLs folders and the
.dll files next to MuZiqMD.exe are the bundled Python and Qt, so nothing
else needs to be installed. MuZiqMD runs as one program, MuZiqMD.exe (it is
Python itself under MuZiqMD's name, with the app in Lib\\site-packages).

Your settings, history and playlists are stored in %APPDATA%\\MuZiqMD, and
downloaded podcast episodes in %LOCALAPPDATA%\\MuZiqMD.

Command line
  MuZiqMD-TUI.exe (full-screen terminal player; --help for commands)  e.g.  MuZiqMD-TUI ls artist:abba
                                      MuZiqMD-TUI play -s genre:jazz

Your devices
  Settings -> Sync shows this computer's address and pairing code. Allow
  MuZiqMD through Windows Firewall when asked (private networks): your
  phone and other computers sync with it, show as connected, and can play
  on it. The Play on button on the player bar also finds TVs and speakers.

Updates
  Settings -> About -> Check for updates downloads the newest version into
  your Downloads folder and puts it in place of this one (MuZiqMD does that
  itself, then opens again).

MuZiqMD is free software under the GNU GPL, version 3 or later (LICENSE.txt).
Source code and releases: https://github.com/cod-ME/MuZiqMD
"""

if __name__ == "__main__":
    if sys.argv[1:2] == ["--check"]:
        m = missing()
        if m:
            print(explain(m))
        sys.exit(1 if m else 0)
    main(*sys.argv[1:4])
