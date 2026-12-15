"""Small helpers shared by the core, the GUI and the CLI.

norm() and hash16() must give exactly the same results as the Android app's
JavaScript versions: song keys and cache file names are built from them and
are shared between synced devices.
"""
import os
import sys
import re
import secrets
import time
import unicodedata
from datetime import datetime

_NON_WORD = re.compile(r"[\W_]+", re.UNICODE)
_MARKS = dict.fromkeys(range(0x300, 0x370))


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "").lower()).translate(_MARKS)
    return _NON_WORD.sub(" ", s).strip()


def hash16(s):
    h1, h2 = 0x811C9DC5, 0x1B873593
    data = str(s).encode("utf-16-le", "surrogatepass")
    for i in range(0, len(data), 2):
        c = data[i] | (data[i + 1] << 8)
        h1 = ((h1 ^ c) * 16777619) & 0xFFFFFFFF
        h2 = ((h2 ^ c) * 2654435761) & 0xFFFFFFFF
    return "%08x%08x" % (h1, h2)


def new_id():
    return secrets.token_hex(8)


def now_ms():
    return int(time.time() * 1000)


_DIGITS = re.compile(r"(\d+)")


def sort_key(s):
    """Natural, case- and accent-insensitive ordering (like Intl.Collator numeric/base)."""
    s = unicodedata.normalize("NFKD", str(s or "")).translate(_MARKS).casefold()
    out = []
    for i, part in enumerate(_DIGITS.split(s)):
        if not part:
            continue
        out.append((0, int(part), "") if i % 2 else (1, 0, part))
    return tuple(out)


def sort_name(s):
    return re.sub(r"^(the|a|an)\s+", "", str(s or ""), flags=re.I)


def basename(p):
    return re.split(r"[\\/]", p)[-1]


def dirname(p):
    i = max(p.rfind("/"), p.rfind("\\"))
    return p[:i] if i > 0 else ""


def title_from_file(f):
    t = re.sub(r"\.[^.]+$", "", f)
    t = re.sub(r"^\s*\d{1,3}\s*[-._)\]]?\s*(?=\S)", "", t)
    return t.replace("_", " ").strip() or f


def split_list(v):
    return [x for x in re.split(r"\s*[;/,]\s*", str(v)) if x] if v else []


def fmt_dur(sec):
    sec = int(round(sec or 0))
    h, m, x = sec // 3600, sec // 60 % 60, sec % 60
    return ("%d:%02d" % (h, m) if h else "%d" % m) + ":%02d" % x


def fmt_date(ms):
    if not ms:
        return ""
    return datetime.fromtimestamp(ms / 1000).strftime("%d %b %Y").lstrip("0")


def month_label(ms):
    if not ms:
        return "Never"
    return datetime.fromtimestamp(ms / 1000).strftime("%B %Y")


def ago(ms):
    if not ms:
        return "never"
    d = (now_ms() - ms) / 1000
    if d < 90:
        return "just now"
    if d < 3600:
        return "%d min ago" % (d // 60)
    if d < 86400:
        return "%d h ago" % (d // 3600)
    if d < 86400 * 30:
        n = int(d // 86400)
        return "%d day%s ago" % (n, "" if n == 1 else "s")
    return fmt_date(ms)


def plural(n, word, many=None):
    return "%s %s" % ("{:,}".format(n), word if n == 1 else (many or word + "s"))


def ui_path(p):
    """Paths are kept with forward slashes everywhere (C:/Music/x.mp3 on Windows)."""
    return p.replace("\\", "/") if os.name == "nt" else p


def fs_path(p):
    if os.name == "nt" and re.fullmatch(r"[A-Za-z]:", p):
        return p + "/"
    return p


def under(p, root):
    if os.name == "nt":
        p, root = p.lower(), root.lower()
    return p == root or p.startswith(root.rstrip("/") + "/")


def release_memory():
    """Collect Python's garbage and hand freed memory back to the system (on Linux the C library
    keeps it for reuse otherwise, so the app looks bigger than it is)."""
    import gc
    gc.collect()
    if sys.platform.startswith("linux"):
        try:
            import ctypes
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except Exception:  # noqa: BLE001
            pass
    elif sys.platform.startswith("win"):
        try:
            import ctypes
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetProcessWorkingSetSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]
            k.SetProcessWorkingSetSize(k.GetCurrentProcess(), ctypes.c_size_t(-1), ctypes.c_size_t(-1))
        except Exception:  # noqa: BLE001
            pass
