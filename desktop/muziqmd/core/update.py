"""Updates from GitHub (github.com/cod-ME/MuZiqMD/releases).

check()     the newest release, and whether it is newer than this one
download()  its package for this computer, into your Downloads folder
install()   puts it in place where MuZiqMD can do that itself:
              Windows   the unzipped folder MuZiqMD runs from (if MuZiqMD may write there): the new files
                        are copied over it after MuZiqMD closes, then it starts again
              Linux     a per-user install (install.sh, in ~/.local/share/muziqmd): install.sh runs again
            Anything else (a system package, running from the source) is left to you: the download is in
            your Downloads folder, with its README.
"""
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile

from .. import VERSION
from .online import NetError, request

REPO = "cod-ME/MuZiqMD"
PAGE = "https://github.com/" + REPO
API = "https://api.github.com/repos/%s/releases/latest" % REPO


class UpdateError(Exception):
    pass


def parse_version(v):
    nums = re.findall(r"\d+", v or "")
    return tuple(int(x) for x in nums[:4]) or (0,)


def newer(a, b):
    """Is version a newer than version b?"""
    return parse_version(a) > parse_version(b)


def platform_key():
    return "windows" if os.name == "nt" else "linux"


def pick_asset(assets, key=None):
    key = key or platform_key()
    want = {"windows": r"-windows-x64\.zip$", "linux": r"-linux\.tar\.gz$", "android": r"\.apk$"}[key]
    for a in assets or []:
        if re.search(want, a.get("name") or "", re.I):
            return a
    return None


def check(timeout=15):
    """-> {"latest", "newer", "notes", "page", "asset"} — raises UpdateError when there's nothing to compare."""
    try:
        status, body = request(API, headers={"Accept": "application/vnd.github+json"}, timeout=timeout)
    except NetError as e:
        raise UpdateError("Couldn’t reach GitHub (%s)" % e) from e
    if status == 404:
        raise UpdateError("No releases have been published on GitHub yet")
    if status == 403:
        raise UpdateError("GitHub is limiting requests from this network right now; try again in a while")
    if status != 200:
        raise UpdateError("GitHub answered HTTP %d" % status)
    try:
        rel = json.loads(body)
    except ValueError as e:
        raise UpdateError("GitHub sent something unexpected") from e
    tag = rel.get("tag_name") or rel.get("name") or ""
    latest = ".".join(str(x) for x in parse_version(tag))
    return {"latest": latest, "newer": newer(latest, VERSION), "notes": rel.get("body") or "",
            "page": rel.get("html_url") or PAGE + "/releases", "asset": pick_asset(rel.get("assets"))}


def downloads_dir():
    """Your Downloads folder (Windows: the known folder; Linux: xdg-user-dir DOWNLOAD)."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            import uuid
            guid = uuid.UUID("374DE290-123F-4565-9164-39C4925E467B")

            class GUID(ctypes.Structure):
                _fields_ = [("data", ctypes.c_ubyte * 16)]
            g = GUID()
            ctypes.memmove(ctypes.byref(g), guid.bytes_le, 16)
            out = ctypes.c_wchar_p()
            fn = ctypes.windll.shell32.SHGetKnownFolderPath
            fn.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
            if fn(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0 and out.value:
                path = out.value
                ctypes.windll.ole32.CoTaskMemFree(out)
                return path
        except Exception:  # noqa: BLE001
            pass
        return os.path.join(os.environ.get("USERPROFILE") or os.path.expanduser("~"), "Downloads")
    try:
        out = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=3).stdout.strip()
        if out and out != os.path.expanduser("~"):
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    return os.path.join(os.path.expanduser("~"), "Downloads")


def download(asset, progress=lambda done, total: None, cancel=None):
    """The release package -> its path in your Downloads folder."""
    import urllib.request
    folder = downloads_dir()
    os.makedirs(folder, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", asset["name"])
    dest = os.path.join(folder, name)
    part = dest + ".part"
    total = int(asset.get("size") or 0)
    req = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "MuZiqMD/" + VERSION})
    try:
        with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or total)
            done = 0
            while True:
                if cancel is not None and cancel.is_set():
                    raise UpdateError("Stopped")
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                progress(done, total)
    except (OSError, ValueError) as e:
        try:
            os.remove(part)
        except OSError:
            pass
        raise UpdateError("The download didn’t finish (%s)" % e) from e
    if total and os.path.getsize(part) != total:
        os.remove(part)
        raise UpdateError("The download was incomplete; try again")
    os.replace(part, dest)
    return dest


# ---- where MuZiqMD runs from, and whether it can update itself there ----
def app_root():
    """Windows: the folder holding MuZiqMD.exe. Linux: the per-user install's app folder. Else None."""
    pkg = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # .../muziqmd
    if os.name == "nt":
        # MuZiqMD\runtime\Lib\site-packages\muziqmd
        root = os.path.normpath(os.path.join(pkg, "..", "..", "..", ".."))
        return root if os.path.isfile(os.path.join(root, "MuZiqMD.exe")) else None
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    mine = os.path.join(data, "muziqmd", "app")
    if os.path.normcase(os.path.dirname(pkg)) == os.path.normcase(mine):
        return mine
    return None


def writable(folder):
    try:
        fd, p = tempfile.mkstemp(dir=folder, prefix=".muziqmd-write-test-")
        os.close(fd)
        os.remove(p)
        return True
    except OSError:
        return False


def can_install():
    root = app_root()
    return bool(root and writable(os.path.dirname(root) if os.name != "nt" else root))


def install(package):
    """Start putting `package` in place. -> True when MuZiqMD should now close (it restarts by itself)."""
    root = app_root()
    if not root:
        raise UpdateError("This copy of MuZiqMD can’t update itself (it was installed by a package manager or runs from "
                          "the source). The new version is in your Downloads folder.")
    work = tempfile.mkdtemp(prefix="muziqmd-update-")
    pid = os.getpid()
    if os.name == "nt":
        with zipfile.ZipFile(package) as z:
            z.extractall(work)
        new = os.path.join(work, "MuZiqMD")
        if not os.path.isfile(os.path.join(new, "MuZiqMD.exe")):
            raise UpdateError("That download doesn’t look like MuZiqMD for Windows")
        script = os.path.join(work, "update.cmd")
        with open(script, "w", newline="\r\n") as f:
            f.write("""@echo off
rem MuZiqMD update: wait for MuZiqMD to close, copy the new version over the old one, start it again.
powershell -NoProfile -ExecutionPolicy Bypass -Command "try {{ Wait-Process -Id {pid} -Timeout 120 -ErrorAction Stop }} catch {{ }}" >nul 2>&1
ping -n 3 127.0.0.1 >nul
robocopy "{new}" "{dest}" /E /R:30 /W:1 /NFL /NDL /NJH /NJS /NP >nul
if not errorlevel 8 goto copied
rem robocopy couldn't: xcopy (with short paths, so spaces don't matter)
for %%I in ("{new}") do set "SRC=%%~sI"
for %%I in ("{dest}") do set "DST=%%~sI"
xcopy %SRC%\\* %DST%\\ /E /Y /I /Q /H /R >nul
:copied
start "" "{dest}\\MuZiqMD.exe"
cd /d "%TEMP%"
rmdir /s /q "{work}"
""".format(pid=pid, new=new, dest=root, work=work))
        flags = 0x00000008 | 0x00000200 | 0x08000000      # detached, new process group, no window
        subprocess.Popen(["cmd.exe", "/c", script], creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    with tarfile.open(package) as t:
        try:
            t.extractall(work, filter="data")
        except TypeError:          # Python before 3.12
            t.extractall(work)
    tops = [d for d in os.listdir(work) if os.path.isfile(os.path.join(work, d, "install.sh"))]
    if not tops:
        raise UpdateError("That download doesn’t look like MuZiqMD for Linux")
    src = os.path.join(work, tops[0])
    venv = os.path.isdir(os.path.join(os.path.dirname(root), "venv"))
    log = os.path.join(work, "install.log")
    launcher = os.path.join(os.path.expanduser("~"), ".local", "bin", "muziqmd")
    script = ("while kill -0 {pid} 2>/dev/null; do sleep 0.4; done; "
              "sh ./install.sh {venv} </dev/null >'{log}' 2>&1 && "
              "(nohup '{launcher}' >/dev/null 2>&1 &) ; cd / ; rm -rf '{work}'").format(
        pid=pid, venv="--venv" if venv else "", log=log, launcher=launcher, work=work)
    subprocess.Popen(["sh", "-c", script], cwd=src, start_new_session=True, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def reveal(path):
    """Show the downloaded file in the file manager."""
    folder = os.path.dirname(path)
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", path])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", folder], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass

