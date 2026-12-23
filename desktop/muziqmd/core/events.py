"""Event-sourced user data (play history, favourites, ratings, playlists,
metadata edits, shuffle profiles, podcast subscriptions and positions).

Every device appends to its own log (events/<device>.jsonl); sync copies the
missing entries between devices, so merging never conflicts. The state here is
a fold over all logs — the same rules as the Android app's events.js.
"""
import threading

from .util import new_id, now_ms


def rating_value(v):
    """A rating: 0 (none) to 5 stars in half steps."""
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        return 0
    v = max(0.0, min(5.0, round(v * 2) / 2))
    return int(v) if v == int(v) else v


def _newer(a, b):
    if not b:
        return True
    return a.get("ts", 0) > b.get("ts", 0) or (a.get("ts", 0) == b.get("ts", 0) and (
        a.get("dev", "") > b.get("dev", "") or (a.get("dev") == b.get("dev") and a.get("seq", 0) > b.get("seq", 0))))


def is_full_play(listened, duration):
    """A listen counts as a play after half the song or four minutes; shorter listens of 10 s+ are skips."""
    if not duration:
        return listened >= 30
    return listened >= min(240, duration * 0.5)


def meta_snapshot(s):
    m = {"ti": s.title, "ar": s.artist, "al": s.album, "aa": s.albumArtist}
    if s.genre:
        m["ge"] = s.genre
    if s.mood:
        m["mo"] = s.mood
    if s.year:
        m["yr"] = s.year
    if s.dur:
        m["du"] = int(round(s.dur))
    if s.podcast:
        m["pod"] = True
        if getattr(s, "host", ""):
            m["ho"] = s.host        # the podcast's host (its feed's author), for listening stats
    if getattr(s, "book", False):
        m["book"] = True
    return m


class EventState:
    def __init__(self, store):
        self.store = store
        self.self_id = store.device_id
        self.listeners = []
        self.lock = threading.RLock()
        self.reset()

    def reset(self):
        self.counts = {}
        self.stats = {}
        self.fav_lww, self.rate_lww = {}, {}
        self.playlists, self.smart = {}, {}
        self.plays = []
        self.meta_by_key = {}
        self.devices = {}
        self.meta_f = {}
        self.overrides = {}
        self.shuffle_profiles = {}
        self.subs = {}
        self.positions = {}
        self.done = {}
        self.ana = {}       # song key -> tempo / key / melody worked out on another device

    def on(self, fn):
        self.listeners.append(fn)

    def emit(self, kind):
        for fn in list(self.listeners):
            fn(kind)

    def song_stat(self, k):
        s = self.stats.get(k)
        if s is None:
            s = self.stats[k] = {"plays": 0, "skips": 0, "secs": 0, "first": 0, "last": 0, "fav": False, "rating": 0}
        return s

    def apply(self, e):
        dev = e.get("dev", "")
        self.counts[dev] = max(self.counts.get(dev, 0), e.get("seq", 0) or 0)
        self.devices.setdefault(dev, dev[:6])
        t = e.get("type")
        k = e.get("k")
        if t == "play":
            s = self.song_stat(k)
            s["secs"] += e.get("d") or 0
            if e.get("full"):
                s["plays"] += 1
                s["last"] = max(s["last"], e.get("ts", 0))
                s["first"] = min(s["first"], e["ts"]) if s["first"] else e.get("ts", 0)
            else:
                s["skips"] += 1
            self.plays.append(e)
            if e.get("m"):
                self.meta_by_key[k] = e["m"]
        elif t == "fav":
            if _newer(e, self.fav_lww.get(k)):
                self.fav_lww[k] = e
                self.song_stat(k)["fav"] = bool(e.get("v"))
        elif t == "rate":
            if _newer(e, self.rate_lww.get(k)):
                self.rate_lww[k] = e
                self.song_stat(k)["rating"] = rating_value(e.get("v"))
        elif t == "pl":
            if _newer(e, self.playlists.get(e.get("id"))):
                self.playlists[e.get("id")] = e
        elif t == "smart":
            if _newer(e, self.smart.get(e.get("id"))):
                self.smart[e.get("id")] = e
        elif t == "device":
            self.devices[dev] = e.get("name") or dev[:6]
        elif t == "meta":
            m = self.meta_f.setdefault(k, {})
            # your own edits beat downloaded values, which beat values worked out from the audio
            pri = {"user": 2, "auto": 0}.get(e.get("src"), 1)
            for f, v in (e.get("f") or {}).items():
                cur = m.get(f)
                if not cur or pri > cur["pri"] or (pri == cur["pri"] and _newer(e, cur)):
                    m[f] = {"v": v, "pri": pri, "ts": e.get("ts", 0), "dev": dev, "seq": e.get("seq", 0)}
            values, art, auto = {}, None, []
            for f, x in m.items():
                if x["v"] is None:
                    continue
                if f == "art":
                    art = x["v"]
                else:
                    values[f] = x["v"]
                    if x["pri"] == 0:
                        auto.append(f)
            self.overrides[k] = {"values": values, "art": art, "auto": auto}
        elif t == "shp":
            if _newer(e, self.shuffle_profiles.get(e.get("id"))):
                self.shuffle_profiles[e.get("id")] = e
        elif t == "sub":
            if _newer(e, self.subs.get(e.get("id"))):
                self.subs[e.get("id")] = e
        elif t == "pos":
            if _newer(e, self.positions.get(k)):
                self.positions[k] = e
        elif t == "done":
            if _newer(e, self.done.get(k)):
                self.done[k] = e
        elif t == "ana":
            # song analysis (BPM, key, melody) from another device, so it needn't be worked out twice
            for key, r in (e.get("items") or {}).items():
                if isinstance(r, dict) and r.get("v"):
                    self.ana[key] = r

    def load(self):
        evs = self.store.all()
        evs.sort(key=lambda e: e.get("ts", 0))
        with self.lock:
            self.reset()
            for e in evs:
                self.apply(e)
        self.emit("load")

    def refresh(self):
        """Apply events written since the last look (after a sync, or by the CLI)."""
        changed = False
        with self.lock:
            for dev, n in self.store.have().items():
                mine = self.counts.get(dev, 0)
                if n > mine:
                    for e in self.store.get(dev, mine):
                        self.apply(e)
                    changed = True
        if changed:
            self.emit("refresh")
        return changed

    def append(self, e):
        e.setdefault("ts", now_ms())
        res = self.store.append(e)
        e.update(res)
        with self.lock:
            self.apply(e)
        self.last = e           # what just happened, for listeners that want more than its kind (plugins)
        self.emit(e["type"])
        return e

    # ---- conveniences ----
    # A song another device plays through this one ("guest|…") isn't in this library: liking or rating it
    # goes to that device instead (where the song is), through this hook (set by the player).
    guest_hook = None       # callable(kind, k, v) -> event-like dict, or None

    def set_fav(self, k, v):
        if self.guest_hook and str(k).startswith("guest|"):
            return self.guest_hook("fav", k, bool(v))
        return self.append({"type": "fav", "k": k, "v": bool(v)})

    def set_rating(self, k, v):
        v = rating_value(v)
        v = int(v) if v == int(v) else v
        if self.guest_hook and str(k).startswith("guest|"):
            return self.guest_hook("rate", k, v)
        return self.append({"type": "rate", "k": k, "v": v})

    def seed_marks(self, k, fav, rating):
        """Show the like and rating another device has for a song it plays through this one (not saved)."""
        with self.lock:
            st = self.song_stat(k)
            st["fav"], st["rating"] = bool(fav), rating_value(rating or 0)
        self.emit("fav")
        self.emit("rate")

    # A playlist lists songs by key. With each one goes a hint (title, artist, album, file name, length) so
    # another device whose copy of the song got a slightly different key (other tags, another file name)
    # still finds it. Hints for songs this device doesn't have are kept from before.
    song_hint = None        # set by the library: key -> [title, artist, album, file, seconds] or None

    def save_playlist(self, pl):
        items = pl.get("items") or []
        old = dict((self.playlists.get(pl.get("id")) or {}).get("hints") or {})
        old.update(pl.get("hints") or {})
        hints = {}
        for k in items:
            h = (self.song_hint(k) if self.song_hint else None) or old.get(k)
            if not h and self.meta_by_key.get(k):
                m = self.meta_by_key[k]
                h = [m.get("ti") or "", m.get("ar") or "", m.get("al") or "", "", 0]
            if h:
                hints[k] = h
        return self.append({"type": "pl", "id": pl.get("id") or new_id(), "name": pl["name"], "items": items,
                            "hints": hints, "del": bool(pl.get("del"))})

    def save_smart(self, sm):
        return self.append({"type": "smart", "id": sm.get("id") or new_id(), "name": sm["name"], "q": sm.get("q") or "",
                            "sort": sm.get("sort"), "del": bool(sm.get("del"))})

    def edit_meta(self, k, fields, src="user"):
        return self.append({"type": "meta", "k": k, "f": fields, "src": src})

    def save_shuffle_profile(self, p):
        return self.append({"type": "shp", "id": p.get("id") or new_id(), "name": p["name"], "cfg": p.get("cfg"),
                            "del": bool(p.get("del"))})

    def list_shuffle_profiles(self):
        return sorted([p for p in self.shuffle_profiles.values() if not p.get("del")], key=lambda p: p.get("name", "").lower())

    def list_subs(self):
        return sorted([p for p in self.subs.values() if not p.get("del")], key=lambda p: (p.get("title") or "").lower())

    def list_playlists(self):
        return sorted([p for p in self.playlists.values() if not p.get("del")], key=lambda p: p.get("name", "").lower())

    def list_smart(self):
        return sorted([p for p in self.smart.values() if not p.get("del")], key=lambda p: p.get("name", "").lower())

    def log_listen(self, song, secs, ended):
        """A listen just finished. Counts as a play past half the song or 4 minutes."""
        if not song or secs < 10 or not song.key:
            return
        dur = song.dur or 0
        full = is_full_play(secs, dur) or (ended and secs >= dur * 0.5)
        self.append({"type": "play", "k": song.key, "ts": now_ms() - int(round(secs * 1000)), "d": int(round(secs)),
                     "full": bool(full), "m": meta_snapshot(song)})
