"""Show up as "MuZiqMD" in task managers and process lists, not as "python3 -m muziqmd".

Linux: the short name (top, ps, pgrep, system monitors) is set with prctl, and the full command line
(ps aux, htop) is written over in place. Windows gets its name from the program that runs it
(MuZiqMD.exe is Python under MuZiqMD's name, see tools/windows/host.c), so there's nothing to do here."""
import ctypes
import sys


def set_process_name(name):
    if not sys.platform.startswith("linux"):
        return
    raw = name.encode("utf-8")
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(15, ctypes.c_char_p(raw[:15]), 0, 0, 0)        # PR_SET_NAME
    except (OSError, AttributeError):
        pass
    try:
        # where the kernel keeps this process's command line (fields 48 and 49 of /proc/self/stat)
        with open("/proc/self/stat", "rb") as f:
            stat = f.read()
        fields = stat[stat.rindex(b")") + 2:].split()
        start, end = int(fields[45]), int(fields[46])
        n = end - start
        if 0 < len(raw) < n <= 1 << 16:
            ctypes.memmove(start, (raw + b"\0").ljust(n, b"\0"), n)
    except (OSError, ValueError, IndexError):
        pass
