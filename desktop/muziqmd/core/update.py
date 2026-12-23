"""Updates from GitHub (github.com/cod-ME/MuZiqMD/releases).

check()     the newest release, and whether it is newer than this one
download()  its package for this computer, into your Downloads folder
install()   puts it in place where MuZiqMD can do that itself:
              Windows   the unzipped folder MuZiqMD runs from (if MuZiqMD may write there): MuZiqMD itself
                        unpacks the new version into that folder and swaps the files in (no script, no
                        helper program), then starts again once it has closed
              Linux     a per-user install (install.sh, in ~/.local/share/muziqmd): install.sh runs again
            Anything else (a system package, running from the source) is left to you: the download is in
            your Downloads folder, with its README.
"""
import json
import os
import re
import shutil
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
        # MuZiqMD\Lib\site-packages\muziqmd
        root = os.path.normpath(os.path.join(pkg, "..", "..", ".."))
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


# Windows can't overwrite a program or library that's in use, but it can rename one: those are moved
# aside with this ending and deleted the next time MuZiqMD starts.
ASIDE = ".old-muziqmd"
restart_with = None       # set by install(): what to start once this copy of MuZiqMD has closed


def _swap_in(new, root):
    """Move every file of the unpacked folder `new` into `root`. All or nothing: if one can't be moved,
    the ones already moved go back."""
    done = []        # (destination, the old file moved aside or None)
    try:
        for d, dirs, files in os.walk(new):
            dirs.sort()
            dest_dir = os.path.normpath(os.path.join(root, os.path.relpath(d, new)))
            os.makedirs(dest_dir, exist_ok=True)
            for f in sorted(files):
                dst = os.path.join(dest_dir, f)
                old = None
                if os.path.lexists(dst):
                    old = dst + ASIDE
                    if os.path.lexists(old):
                        os.replace(old, old + "-%d" % len(done))  # one left from before and still in use
                    os.replace(dst, old)
                os.replace(os.path.join(d, f), dst)
                done.append((dst, old))
    except OSError as e:
        for dst, old in reversed(done):
            try:
                if old:
                    os.replace(old, dst)
                else:
                    os.remove(dst)
            except OSError:
                pass
        raise UpdateError("MuZiqMD couldn’t put the new files in place (%s)" % e) from e
    # the files the new version no longer has, in the app's own package: an old module left behind
    # could still be imported
    new_pkg = {os.path.normcase(dst) for dst, _ in done}
    pkg = os.path.join(root, "Lib", "site-packages", "muziqmd")
    for d, _, files in os.walk(pkg):
        for f in files:
            full = os.path.join(d, f)
            if os.path.normcase(full) not in new_pkg and not f.endswith(ASIDE) and "__pycache__" not in d:
                try:
                    os.replace(full, full + ASIDE)
                except OSError:
                    pass
    for _, old in done:
        if old:
            try:
                os.remove(old)       # not in use: gone now (the rest go at the next start)
            except OSError:
                pass


def tidy_after_update():
    """At start-up on Windows: delete what the last update moved aside, and the "runtime" folder a
    version before 2.7 ran from. Quick when there's nothing to do."""
    root = app_root() if os.name == "nt" else None
    if not root:
        return
    marker = os.path.join(root, "Lib", "site-packages", "muziqmd", "__init__.py")
    old_runtime = os.path.join(root, "runtime")
    if os.path.isfile(os.path.join(old_runtime, "Lib", "site-packages", "muziqmd", "__init__.py")) and os.path.isfile(marker):
        shutil.rmtree(old_runtime, ignore_errors=True)
    flag = os.path.join(root, ".muziqmd-updated")
    if not os.path.exists(flag):
        return
    left = 0
    for d, dirs, files in os.walk(root):
        for f in files:
            if ASIDE in f:
                try:
                    os.remove(os.path.join(d, f))
                except OSError:
                    left += 1
    shutil.rmtree(os.path.join(root, ".update"), ignore_errors=True)
    if not left:
        try:
            os.remove(flag)
        except OSError:
            pass


def install(package, restart=True):
    """Put `package` in place. -> True when MuZiqMD should now close (it starts again by itself, unless
    restart=False: an automatic update put in place as MuZiqMD closes, used the next time it starts)."""
    global restart_with
    root = app_root()
    if not root:
        raise UpdateError("This copy of MuZiqMD can’t update itself (it was installed by a package manager or runs from "
                          "the source). The new version is in your Downloads folder.")
    pid = os.getpid()
    if os.name == "nt":
        # unpacked inside the app's folder (the same drive, so the files move instead of being copied)
        work = os.path.join(root, ".update")
        shutil.rmtree(work, ignore_errors=True)
        try:
            with zipfile.ZipFile(package) as z:
                z.extractall(work)
        except (OSError, zipfile.BadZipFile) as e:
            shutil.rmtree(work, ignore_errors=True)
            raise UpdateError("The download couldn’t be unpacked (%s)" % e) from e
        new = os.path.join(work, "MuZiqMD")
        if not (os.path.isfile(os.path.join(new, "MuZiqMD.exe")) and os.path.isdir(os.path.join(new, "Lib"))):
            shutil.rmtree(work, ignore_errors=True)
            raise UpdateError("That download doesn’t look like MuZiqMD for Windows")
        with open(os.path.join(root, ".muziqmd-updated"), "w") as f:
            f.write("tidy up at the next start\n")
        _swap_in(new, root)
        shutil.rmtree(work, ignore_errors=True)
        restart_with = [os.path.join(root, "MuZiqMD.exe"), "--after-update", str(pid)] if restart else None
        return True
    work = tempfile.mkdtemp(prefix="muziqmd-update-")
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
    again = "(nohup '{launcher}' >/dev/null 2>&1 &)" if restart else "true"
    script = ("while kill -0 {pid} 2>/dev/null; do sleep 0.4; done; "
              "sh ./install.sh {venv} </dev/null >'{log}' 2>&1 && " + again + " ; cd / ; rm -rf '{work}'").format(
        pid=pid, venv="--venv" if venv else "", log=log, launcher=launcher, work=work)
    subprocess.Popen(["sh", "-c", script], cwd=src, start_new_session=True, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def restart_if_updated():
    """After the app has closed (Windows): start the new version."""
    if not restart_with:
        return
    try:
        flags = 0x00000008 | 0x00000200        # detached, its own process group
        subprocess.Popen(restart_with, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def wait_for_old(pid, timeout=30):
    """Started by an update: wait (a little) for the old copy to finish closing."""
    import time
    end = time.time() + timeout
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x00100000, False, int(pid))         # SYNCHRONIZE
        if h:
            k.WaitForSingleObject(h, int(timeout * 1000))
            k.CloseHandle(h)
        return
    while time.time() < end:
        try:
            os.kill(int(pid), 0)
        except (OSError, ValueError):
            return
        time.sleep(0.2)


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

