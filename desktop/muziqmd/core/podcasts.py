"""Podcasts: subscriptions (synced), feeds, streaming or downloaded episodes.
Episode keys and download names match the Android app, so resume points and
"played" marks sync between devices."""
import os
import re
import threading
from datetime import datetime

from .library import Song
from .online import NetError, download, fetch_feed
from .store import read_json, write_json
from .util import hash16, now_ms, ui_path


MARKER = ".muziqmd-downloads"   # in a downloads folder: the music scan leaves its episodes out of your songs


def mark_downloads(folder):
    try:
        os.makedirs(folder, exist_ok=True)
        m = os.path.join(folder, MARKER)
        if not os.path.exists(m):
            open(m, "w").close()
    except OSError:
        pass


def episode_file(feed_id, ep):
    m = re.search(r"\.(mp3|m4a|aac|ogg|opus|wav)(\?|$)", ep["url"], re.I)
    return "podcasts/%s/%s.%s" % (feed_id, hash16(ep["key"]), (m.group(1) if m else "mp3").lower())


def episode_song(feed, ep, local_path=None):
    s = Song(p=local_path or ep["url"], r="", s=0, m=0, a=ep.get("date") or 0, t={}, cv=None)
    s.url = ep["url"]
    s.remote = not local_path
    s.podcast = True
    s.key = ep["key"]
    s.edited = False
    s.title = ep.get("title") or "Episode"
    s.artist = s.album = s.albumArtist = feed.get("title") or "Podcast"
    s.host = feed.get("author") or ""
    s.artists = [s.artist]
    s.albumKey = "pod|" + feed["id"]
    s.genre, s.genres, s.mood, s.moods = "Podcast", ["Podcast"], "", []
    s.year = datetime.fromtimestamp(ep["date"] / 1000).year if ep.get("date") else 0
    s.dur = ep.get("dur") or 0
    s.track = s.disc = s.bpm = s.trackTotal = s.discTotal = 0
    s.file, s.dir, s.ext = s.title, "", "mp3"
    s.image = ep.get("image") or feed.get("image")
    s.codec, s.composer, s.comment, s.compilation, s.lossless = "Podcast", "", "", False, False
    s.artOverride = s.artCache = None
    s._search = None
    return s


class Podcasts:
    def __init__(self, cfg, data, state, settings=None):
        self.cfg, self.data, self.state, self.settings = cfg, data, state, settings
        self.feeds = {}
        self.lock = threading.Lock()
        self.downloading = {}   # file name -> progress 0..1
        self.cancels = {}       # file name -> Event that stops that download
        self.quitting = threading.Event()   # the app is closing: every download stops

    # ---- where downloads go: Settings → Podcasts (your data folder unless you pick one) ----
    def root(self):
        d = (self.settings.get("downloadDir") if self.settings is not None else "") or ""
        return os.path.expanduser(d) if d else self.data

    def _roots(self):
        """Where to look for a downloaded episode: the folder in use, then the default one."""
        out = [self.root()]
        if os.path.normcase(os.path.abspath(self.data)) != os.path.normcase(os.path.abspath(out[0])):
            out.append(self.data)
        return out

    def move_downloads(self, old_root, new_root, progress=None):
        """After you pick another download folder: move what's already downloaded there."""
        import shutil
        src = os.path.join(old_root, "podcasts")
        if not os.path.isdir(src) or os.path.abspath(src) == os.path.abspath(os.path.join(new_root, "podcasts")):
            return 0
        moved = 0
        for dirpath, _, files in os.walk(src):
            for f in files:
                if f.endswith(".part"):
                    continue
                a = os.path.join(dirpath, f)
                b = os.path.join(new_root, "podcasts", os.path.relpath(a, src))
                try:
                    os.makedirs(os.path.dirname(b), exist_ok=True)
                    shutil.move(a, b)
                    moved += 1
                    if progress:
                        progress(moved)
                except OSError:
                    pass
        return moved

    def stop_all(self):
        """The app is closing: stop every download (their part files are removed)."""
        self.quitting.set()
        for ev in list(self.cancels.values()):
            ev.set()

    def subs(self):
        return self.state.list_subs()

    def _cache(self, sid):
        return os.path.join(self.cfg, "cache", "feed-%s.json" % sid)

    def feed(self, sub, force=False):
        sid = sub["id"]
        if not force and sid in self.feeds:
            return self.feeds[sid]
        if not force:
            c = read_json(self._cache(sid))
            if c and now_ms() - c.get("fetched", 0) < 6 * 3600e3:
                self.feeds[sid] = c
                return c
        try:
            f = fetch_feed(sub["url"])
        except NetError:
            c = read_json(self._cache(sid))  # offline: use what we had
            if c:
                self.feeds[sid] = c
                return c
            raise
        f["fetched"], f["id"] = now_ms(), sid
        self.feeds[sid] = f
        write_json(self._cache(sid), f)
        return f

    def subscribe(self, url, title=""):
        url = url.strip()
        if not re.match(r"^https?://", url, re.I):
            url = "https://" + url
        sid = hash16(url)
        f = fetch_feed(url)
        self.state.append({"type": "sub", "id": sid, "url": url, "title": f.get("title") or title, "image": f.get("image") or ""})
        f["id"], f["fetched"] = sid, now_ms()
        self.feeds[sid] = f
        write_json(self._cache(sid), f)
        return f

    def unsubscribe(self, sub):
        self.state.append({"type": "sub", "id": sub["id"], "url": sub["url"], "title": sub.get("title"), "del": True})
        import shutil
        for r in self._roots():
            shutil.rmtree(os.path.join(r, "podcasts", sub["id"]), ignore_errors=True)

    def local_path(self, feed, ep):
        name = episode_file(feed["id"], ep)
        for r in self._roots():
            p = os.path.join(r, name)
            if os.path.exists(p):
                return ui_path(p)
        return None

    def download_state(self, feed, ep):
        """"done" (downloaded), a number 0..1 while downloading, or None."""
        name = episode_file(feed["id"], ep)
        if name in self.downloading:
            return self.downloading[name]
        return "done" if self.local_path(feed, ep) else None

    def cancel_download(self, feed, ep):
        ev = self.cancels.get(episode_file(feed["id"], ep))
        if ev is not None:
            ev.set()

    def song(self, feed, ep):
        return episode_song(feed, ep, self.local_path(feed, ep))

    def download(self, feed, ep, progress=None):
        """Download an episode (once: a downloaded or downloading episode isn't fetched again)."""
        name = episode_file(feed["id"], ep)
        with self.lock:
            if name in self.downloading or self.local_path(feed, ep):
                return False
            if self.quitting.is_set():
                raise NetError("cancelled")
            self.downloading[name] = 0.0
            cancel = self.cancels[name] = threading.Event()

        def prog(n, total):
            self.downloading[name] = n / total if total else 0.0
            if progress:
                progress(n, total)
        try:
            mark_downloads(os.path.join(self.root(), "podcasts"))
            download(ep["url"], os.path.join(self.root(), name), limit=2 << 30, progress=prog, timeout=60, cancel=cancel)
        finally:
            self.downloading.pop(name, None)
            self.cancels.pop(name, None)
        return True

    def delete_download(self, feed, ep):
        for r in self._roots():
            try:
                os.remove(os.path.join(r, episode_file(feed["id"], ep)))
            except OSError:
                pass

    def played(self, key):
        d = self.state.done.get(key)
        return bool(d and d.get("v"))

    def set_played(self, key, v=True):
        self.state.append({"type": "done", "k": key, "v": bool(v)})
        if not v:
            self.state.append({"type": "pos", "k": key, "t": 0})
