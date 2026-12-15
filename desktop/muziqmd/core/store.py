"""Config folder layout and the append-only event store.

~/.config/muziqmd/
    device.json      this device's id + name
    settings.json    UI settings (library folders, lyrics, prices...)
    library.json     scanned song metadata cache
    state.json       queue / playback position
    sync.json        sync server port + pairing code
    events/<device>.jsonl   play history, favourites, ratings, playlists (one log per device)
    lyrics/<hash>.json      cached lyrics
"""
import json
import os
import re
import secrets
import socket
import threading

DEV_RE = re.compile(r"^[0-9a-f]{8,32}$")
STORE_RE = re.compile(r"^((settings|library|state)\.json|lyrics/[0-9a-f]{16}\.json|cache/[a-z0-9_.-]{1,80}\.json)$")
DOWNLOAD_RE = re.compile(r"^(art/u?[0-9a-f]{15,16}\.jpg|podcasts/[0-9a-f]{16}/[0-9a-f]{16}\.(mp3|m4a|aac|ogg|opus|wav))$")
CACHE_RE = re.compile(r"^(art/u?[0-9a-f]{15,16}\.jpg)$")


IS_WIN = os.name == "nt"


def data_dir(override=None):
    """Downloaded podcast episodes (big files) live outside the config folder."""
    d = override or os.environ.get("MUZIQMD_DATA")
    if not d:
        if IS_WIN:
            d = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local"), "MuZiqMD")
        else:
            base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
            d = os.path.join(base, "muziqmd")
    os.makedirs(os.path.join(d, "podcasts"), exist_ok=True)
    return d


def config_dir(override=None):
    """~/.config/muziqmd on Linux, %APPDATA%\\MuZiqMD on Windows."""
    d = override or os.environ.get("MUZIQMD_CONFIG")
    if not d:
        if IS_WIN:
            d = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~\\AppData\\Roaming"), "MuZiqMD")
        else:
            base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
            d = os.path.join(base, "muziqmd")
            old = os.path.join(base, "riffle")  # first builds were called Riffle: carry their data over
            if not os.path.exists(d) and os.path.isdir(old):
                import shutil
                shutil.copytree(old, d)
    for sub in ("events", "lyrics", "art", "cache"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    return d


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_atomic(path, data: bytes):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp-" + secrets.token_hex(4)
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write_json(path, obj):
    write_atomic(path, json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


class Device:
    def __init__(self, cfg):
        self.path = os.path.join(cfg, "device.json")
        d = read_json(self.path, {}) or {}
        if not DEV_RE.match(d.get("id", "")):
            d = {"id": secrets.token_hex(8), "name": socket.gethostname() or ("Windows PC" if IS_WIN else "Linux PC")}
            write_json(self.path, d)
        self.id, self.name = d["id"], d.get("name") or socket.gethostname() or "Computer"

    def rename(self, name):
        self.name = name.strip()[:60] or self.name
        write_json(self.path, {"id": self.id, "name": self.name})


class FileLock:
    """Lock shared with the command-line tool, so both can write history safely."""

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        import time
        start = time.time()
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > 10:
                        os.remove(self.path)  # stale
                        continue
                except OSError:
                    continue
                if time.time() - start > 15:
                    raise TimeoutError("event log is locked")
                time.sleep(0.02)

    def __exit__(self, *a):
        try:
            os.remove(self.path)
        except OSError:
            pass


class EventStore:
    MAX_EVENT = 256 * 1024

    def __init__(self, cfg, device_id):
        self.dir = os.path.join(cfg, "events")
        self.device_id = device_id
        self.lock = threading.Lock()
        self.flock = FileLock(os.path.join(self.dir, ".lock"))
        self.sizes = {}
        self.counts = {}
        for name in os.listdir(self.dir):
            if name.endswith(".jsonl") and DEV_RE.match(name[:-6]):
                self.counts[name[:-6]] = self._count(name[:-6])

    def _file(self, dev):
        if not DEV_RE.match(dev):
            raise ValueError("bad device id")
        return os.path.join(self.dir, dev + ".jsonl")

    def _count(self, dev):
        n = 0
        with open(self._file(dev), "rb") as f:
            for line in f:
                if line.strip():
                    n += 1
        self.sizes[dev] = os.path.getsize(self._file(dev))
        return n

    def _refresh(self):
        """Pick up entries another process (the CLI) wrote since we last looked."""
        for name in os.listdir(self.dir):
            if name.endswith(".jsonl") and DEV_RE.match(name[:-6]):
                dev = name[:-6]
                try:
                    size = os.path.getsize(os.path.join(self.dir, name))
                except OSError:
                    continue
                if self.sizes.get(dev) != size:
                    self.counts[dev] = self._count(dev)

    def have(self):
        with self.lock:
            self._refresh()
            return dict(self.counts)

    def _write(self, dev, events):
        with open(self._file(dev), "ab") as f:
            for e in events:
                f.write(json.dumps(e, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
            f.flush()
            os.fsync(f.fileno())
        self.sizes[dev] = os.path.getsize(self._file(dev))

    def append(self, event):
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            raise ValueError("event must be an object with a type")
        if len(json.dumps(event)) > self.MAX_EVENT:
            raise ValueError("event too large")
        with self.lock, self.flock:
            self._refresh()
            seq = self.counts.get(self.device_id, 0) + 1
            event["dev"], event["seq"] = self.device_id, seq
            self._write(self.device_id, [event])
            self.counts[self.device_id] = seq
        return {"dev": self.device_id, "seq": seq}

    def get(self, dev, after=0):
        with self.lock:
            self._refresh()
        if dev not in self.counts:
            return []
        out = []
        with open(self._file(dev), "rb") as f:
            for i, line in enumerate(f):
                if i >= after and line.strip():
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        out.append({"type": "corrupt", "dev": dev, "seq": i + 1, "ts": 0})
        return out

    def all(self):
        with self.lock:
            self._refresh()
        out = []
        for dev in list(self.counts):
            out.extend(self.get(dev))
        return out

    def import_events(self, events):
        """Append events from other devices, keeping each log gap-free."""
        by_dev = {}
        for e in events:
            if not isinstance(e, dict):
                continue
            dev, seq = e.get("dev"), e.get("seq")
            if not isinstance(dev, str) or not DEV_RE.match(dev) or not isinstance(seq, int):
                continue
            if dev == self.device_id or len(json.dumps(e)) > self.MAX_EVENT:
                continue
            by_dev.setdefault(dev, []).append(e)
        imported = 0
        with self.lock, self.flock:
            self._refresh()
            for dev, evs in by_dev.items():
                evs.sort(key=lambda e: e["seq"])
                n = self.counts.get(dev, 0)
                fresh = []
                for e in evs:
                    if e["seq"] == n + 1:
                        fresh.append(e)
                        n += 1
                if fresh:
                    self._write(dev, fresh)
                    self.counts[dev] = n
                    imported += len(fresh)
        return imported
