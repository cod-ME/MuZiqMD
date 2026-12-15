"""Crash reports, and a safe start after crashes.

- Every run writes a log (logs/muziqmd.log in the config folder): what the app prints, Python errors,
  Qt's warnings. When the app has no console (the Windows app, a desktop launcher), that's where
  print() and error messages go instead of nowhere.
- A hard crash (an access violation in a library, a Python fatal error) leaves the stack of every
  thread in crash/fault.log, through Python's faulthandler.
- At the next start, if the last run didn't close normally, a crash report is put together in
  crash/: what was running when it died, the end of the log, the version and system. The app says
  so and can show it (Settings → About → Crash reports).
- If the app crashed within half a minute of starting twice in a row, it starts in safe mode: the
  things that run at start-up (picking up the last song, automatic volume, media keys, the
  visualiser, sync, scanning) stay off for that session, so you can get in and look."""
import faulthandler
import json
import os
import platform
import sys
import threading
import time
import traceback

from .. import VERSION

STARTUP_SECS = 30           # a crash sooner than this after starting counts as a crash at start-up
SAFE_AFTER = 2              # start-up crashes in a row before safe mode
KEEP_REPORTS = 20
LOG_MAX = 1 << 20           # the log is rolled over at 1 MB (one old copy kept)

_state = {"dir": None, "fault": None, "log": None, "report": None, "safe": False, "started": 0.0, "stream": None}


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _tail(path, n=120):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except OSError:
        return ""


def system_info():
    try:
        from PySide6 import __version__ as pyside
        from PySide6.QtCore import qVersion
        qt = "%s (PySide6 %s)" % (qVersion(), pyside)
    except Exception:  # noqa: BLE001
        qt = "?"
    try:
        import av
        pyav = av.__version__
    except Exception:  # noqa: BLE001
        pyav = "?"
    return ("MuZiqMD %s\n%s %s (%s)\nPython %s\nQt %s\nPyAV %s\nProgram: %s" % (
        VERSION, platform.system(), platform.release(), platform.version(), sys.version.split()[0], qt, pyav,
        sys.executable))


class _Log:
    """A file stream for print() and error output when there's no console (and a copy when there is)."""

    def __init__(self, path, echo=None):
        self.path, self.echo = path, echo
        self.lock = threading.Lock()
        self.f = open(path, "a", encoding="utf-8", errors="replace", buffering=1)

    def write(self, s):
        if not s:
            return 0
        with self.lock:
            try:
                self.f.write(s)
                if self.f.tell() > LOG_MAX:
                    self.f.close()
                    os.replace(self.path, self.path + ".1")
                    self.f = open(self.path, "a", encoding="utf-8", errors="replace", buffering=1)
            except (OSError, ValueError):
                pass
        if self.echo is not None:
            try:
                self.echo.write(s)
            except Exception:  # noqa: BLE001
                pass
        return len(s)

    def flush(self):
        try:
            self.f.flush()
        except (OSError, ValueError):
            pass
        if self.echo is not None:
            try:
                self.echo.flush()
            except Exception:  # noqa: BLE001
                pass

    def isatty(self):
        return False

    def fileno(self):
        return self.f.fileno()


def log(*parts):
    """A line in the log (and on the console, if there is one)."""
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(p) for p in parts) + "\n"
    out = _state.get("stream") or sys.stderr
    try:
        if out is not None:
            out.write(line)
    except Exception:  # noqa: BLE001
        pass


def start(cfg_dir):
    """Call first thing: the log (where print() and errors go) and the hooks for uncaught errors.
    The crash files are only looked at once this copy of the app knows it's the one that runs
    (claim()); a second copy that hands over to the first and closes leaves them alone."""
    crash = os.path.join(cfg_dir, "crash")
    logs = os.path.join(cfg_dir, "logs")
    os.makedirs(crash, exist_ok=True)
    os.makedirs(logs, exist_ok=True)
    _state["dir"] = crash
    _state["started"] = time.time()
    log_path = os.path.join(logs, "muziqmd.log")
    _state["log"] = log_path

    # the log. Errors always go there (and to the console, if there is one); print() goes there too
    # when there's no console to print to.
    try:
        err = sys.stderr if sys.stderr is not None and not isinstance(sys.stderr, _Log) else None
        stream = _Log(log_path, echo=err)
        _state["stream"] = stream
        if sys.stdout is None:
            sys.stdout = stream
        sys.stderr = stream
    except OSError:
        pass

    # errors nobody caught
    def hook(t, v, tb):
        text = "".join(traceback.format_exception(t, v, tb))
        log("Uncaught error:\n" + text)
        _error_report("Uncaught error", text)
    sys.excepthook = hook

    def thook(args):
        if args.exc_type is SystemExit:
            return
        text = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        log("Error in thread %s:\n%s" % (getattr(args.thread, "name", "?"), text))
    threading.excepthook = thook


def claim():
    """This copy of the app is the one that runs: make a report of the last run if it crashed,
    decide on safe mode, and start catching hard crashes. Returns the report (or None)."""
    crash, log_path = _state["dir"], _state["log"]
    if not crash:
        return None
    marker = _read_json(os.path.join(crash, "running.json"))
    fault_path = os.path.join(crash, "fault.log")
    fault = ""
    try:
        with open(fault_path, encoding="utf-8", errors="replace") as f:
            fault = f.read().strip()
    except OSError:
        pass
    st = _read_json(os.path.join(crash, "state.json")) or {}
    report = None
    if marker and marker.get("pid") != os.getpid():
        alive = (marker.get("last") or marker.get("started") or 0) - (marker.get("started") or 0)
        early = not marker.get("past_startup") and alive < STARTUP_SECS
        st["early"] = (st.get("early", 0) + 1) if early else 0
        report = _make_report(crash, marker, fault, log_path, early)
    else:
        st["early"] = 0
    _state["safe"] = st.get("early", 0) >= SAFE_AFTER
    if _state["safe"]:
        st["early"] = 0      # one safe start; if it crashes again at start-up, the count starts over
    try:
        _write_json(os.path.join(crash, "state.json"), st)
    except OSError:
        pass
    _state["report"] = report
    log("==== MuZiqMD %s started%s ====" % (VERSION, " (safe mode)" if _state["safe"] else ""))

    # hard crashes: the stack of every thread into fault.log
    try:
        f = open(fault_path, "w", encoding="utf-8")
        faulthandler.enable(file=f, all_threads=True)
        _state["fault"] = f
    except (OSError, RuntimeError, ValueError):
        pass
    try:
        _write_json(os.path.join(crash, "running.json"), {"pid": os.getpid(), "started": time.time(),
                                                         "last": time.time(), "version": VERSION, "past_startup": False})
        _state["owner"] = True
    except OSError:
        pass
    _prune(crash)
    return report


def _alive(pid):
    """Is that process still running?"""
    if not pid:
        return False
    if os.name == "nt":
        try:
            import ctypes
            k = ctypes.windll.kernel32
            k.OpenProcess.restype = ctypes.c_void_p
            h = k.OpenProcess(0x1000, False, int(pid))       # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            code = ctypes.c_ulong()
            ok = k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
            k.CloseHandle(ctypes.c_void_p(h))
            return bool(ok) and code.value == 259            # STILL_ACTIVE
        except Exception:  # noqa: BLE001
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False


def _is_console(stream):
    try:
        return stream.isatty()
    except Exception:  # noqa: BLE001
        return False


def heartbeat(past_startup=None):
    """Called now and then while running (and once start-up is over), so a crash report can tell
    how long the app had been up."""
    d = _state["dir"]
    if not d or not _state.get("owner"):
        return
    p = os.path.join(d, "running.json")
    m = _read_json(p) or {"pid": os.getpid(), "started": _state["started"], "version": VERSION}
    m["last"] = time.time()
    if past_startup:
        m["past_startup"] = True
    try:
        _write_json(p, m)
    except OSError:
        pass


def install_qt_messages():
    """Qt's warnings and errors go to the log; a Qt fatal error leaves a crash report first."""
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except ImportError:
        return
    names = {QtMsgType.QtDebugMsg: "debug", QtMsgType.QtInfoMsg: "info", QtMsgType.QtWarningMsg: "warning",
             QtMsgType.QtCriticalMsg: "critical", QtMsgType.QtFatalMsg: "FATAL"}

    def handler(kind, context, msg):
        if kind == QtMsgType.QtDebugMsg:
            return
        log("Qt %s: %s" % (names.get(kind, "?"), msg))
        if kind == QtMsgType.QtFatalMsg:
            _error_report("Qt fatal error", msg)
    qInstallMessageHandler(handler)


def clean_exit():
    """The app is closing normally: no crash report next time."""
    d = _state["dir"]
    if not d or not _state.get("owner"):
        return
    try:
        os.remove(os.path.join(d, "running.json"))
    except OSError:
        pass
    try:
        faulthandler.disable()
        if _state["fault"]:
            _state["fault"].close()
        open(os.path.join(d, "fault.log"), "w").close()
    except (OSError, RuntimeError, ValueError):
        pass
    log("==== closed normally ====")


def safe_mode():
    return _state["safe"]


def last_report():
    """The crash report made at this start for the run before (or None)."""
    return _state["report"]


def reports():
    """Crash reports, newest first: [(path, time)]."""
    d = _state["dir"]
    if not d or not os.path.isdir(d):
        return []
    out = [(os.path.join(d, f), os.path.getmtime(os.path.join(d, f)))
           for f in os.listdir(d) if f.startswith(("crash-", "error-")) and f.endswith(".txt")]
    return sorted(out, key=lambda x: -x[1])


def folder():
    return _state["dir"]


def log_path():
    return _state["log"]


def _make_report(crash, marker, fault, log_path, early):
    when = time.strftime("%Y%m%d-%H%M%S", time.localtime(marker.get("last") or marker.get("started") or time.time()))
    path = os.path.join(crash, "crash-%s.txt" % when)
    up = (marker.get("last") or 0) - (marker.get("started") or 0)
    lines = [
        "MuZiqMD crash report",
        "=" * 20,
        "The last run (version %s) didn't close normally, %s." % (
            marker.get("version", "?"), "less than a minute after it started" if up < 60 else
            "about %d minutes after it started" % round(up / 60)),
        "It crashed while starting up." if early else "",
        "",
        "What each thread was doing when it stopped:" if fault else
        "No stack was recorded (the app may have been ended from outside, or the computer shut down).",
        fault or "",
        "",
        "System:",
        system_info(),
        "",
        "The end of the log:",
        _tail(log_path),
    ]
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    except OSError:
        return None
    return path


def _error_report(title, text):
    d = _state["dir"]
    if not d:
        return
    path = os.path.join(d, "error-%s.txt" % time.strftime("%Y%m%d-%H%M%S"))
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("MuZiqMD %s\n%s\n\n%s\n\nSystem:\n%s\n\nThe end of the log:\n%s" % (
                title, "=" * 20, text, system_info(), _tail(_state["log"] or "")))
    except OSError:
        pass


def _prune(d):
    rs = sorted((f for f in os.listdir(d) if f.startswith(("crash-", "error-"))),
                key=lambda f: os.path.getmtime(os.path.join(d, f)), reverse=True)
    for f in rs[KEEP_REPORTS:]:
        try:
            os.remove(os.path.join(d, f))
        except OSError:
            pass
