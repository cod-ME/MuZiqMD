"""Core: everything except the window — config, history, library, online
features, sync, background jobs. Used by the GUI and the CLI."""
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import lyrics as lyricsmod
from .events import EventState
from .library import Library
from .online import NetError, Related, fetch_album_art, fetch_moods
from .podcasts import Podcasts
from .settings import Settings
from .analysis import Analyzer
from .smartdj import LyricsIndex, SmartDJ
from .store import Device, EventStore, config_dir, data_dir, read_json, write_json
from .sync import SyncServer, discover, sync_peer
from .util import hash16, now_ms


class Core:
    def __init__(self, cfg=None, data=None, sync_server=False):
        self.cfg = config_dir(cfg)
        self.data = data_dir(data)
        self.device = Device(self.cfg)
        self.store = EventStore(self.cfg, self.device.id)
        if not self.store.have().get(self.device.id):
            self.store.append({"type": "device", "name": self.device.name, "ts": now_ms()})
        self.state = EventState(self.store)
        self.settings = Settings(self.cfg)
        self.library = Library(self.cfg, self.state)
        self.state.song_hint = self.library.song_hint
        self.related = Related(self.cfg)
        self.analysis = Analyzer(self.cfg, self.state)
        self.lyrics_index = LyricsIndex(self.cfg)
        self.dj = SmartDJ(self.library, self.state, self.related, self.analysis, self.lyrics_index)
        self.podcasts = Podcasts(self.cfg, self.data, self.state, self.settings)
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="muziqmd-job")
        self.sync_server = SyncServer(self.cfg, self.store, self.device, self._synced_in) if sync_server else None
        self.on_synced = None          # callback(imported, peer_name) from the sync server thread
        from .link import Link
        self.link = Link(self)          # your other devices: connected or not, playing on them
        if self.sync_server:
            self.sync_server.link = self.link
        self.autofetch_status = ""
        self._autofetch_stop = threading.Event()
        self._autofetch_running = False

    def load(self):
        self.state.load()
        self._apply_lib_opts()
        self.library.load()
        # results from before analysis was shared between devices: share them once
        try:
            self.analysis.publish()
        except Exception:  # noqa: BLE001
            pass

    def _apply_lib_opts(self):
        s = self.settings
        self.library.opts = {"guess": s.get("guessFromFolders", True), "podcastRoots": s.get("podcastRoots") or [],
                             "audiobookRoots": s.get("audiobookRoots") or [], "video": s.get("videoFiles", True) is not False}

    def start_sync_server(self):
        if self.sync_server:
            self.sync_server.restart()
            if not getattr(self, "_link_started", False):
                self._link_started = True
                self.link.start()

    def _synced_in(self, imported, peer):
        if self.on_synced:
            self.on_synced(imported, peer)

    def scan(self, progress=lambda *a: None, full=False):
        self._apply_lib_opts()
        return self.library.scan(self.settings.get("roots") or [], progress, full)

    # ---- sync to other devices ----
    def sync_peers(self, only=None):
        """Sync with every paired device (or only those whose ids are in `only`)."""
        out = []
        for peer in self.settings.get("peers") or []:
            if only is not None and peer.get("id") not in only:
                continue
            try:
                r = sync_peer(peer, self.store, self.device)
                peer["last"] = now_ms()
                peer["name"] = (r.get("peer") or {}).get("name") or peer.get("name")
                peer.pop("error", None)
                out.append((peer, r, None))
            except (NetError, ValueError, OSError) as e:
                peer["error"] = str(e)
                out.append((peer, None, str(e)))
        # a device paired twice (once at an old address) is now one device
        seen, peers = set(), []
        for p in self.settings.get("peers") or []:
            if p.get("id") and p["id"] in seen:
                continue
            seen.add(p.get("id"))
            peers.append(p)
        self.settings["peers"] = peers
        self.settings.save()
        return out

    def discover(self):
        return discover(self.device.id)

    # ---- metadata edits ----
    def edit(self, songs, fields, art=None):
        """Save edits for songs (stored as synced overrides; files are not changed)."""
        for s in songs:
            f = dict(fields)
            if art is not None:
                f["art"] = art
            if f:
                self.state.edit_meta(s.key, f, "user")
        self.library.rehydrate()

    def save_cover(self, songs, data):
        """Your own picture for an album/songs: stored as art/u<hash>.jpg and synced as an override."""
        name = "art/u%s.jpg" % hash16(songs[0].albumKey + str(now_ms()))[:15]
        from .store import write_atomic
        write_atomic(os.path.join(self.cfg, name), data)
        self.library.art_index.add(name)
        self.edit(songs, {}, art=name)
        return name

    # ---- lyrics ----
    def lyrics(self, song, force=False, only=None):
        return lyricsmod.get_lyrics(self.cfg, song, self.settings, force=force, only=only)

    # ---- background downloads: art, lyrics, moods ----
    def autofetch(self, status=lambda s: None, changed=lambda: None):
        """Missing album art, lyrics and moods. Polite pacing; remembers misses (retries after a month)."""
        if self._autofetch_running:
            return
        S = self.settings
        if not (S.get("autoArt") or S.get("autoLyrics") or S.get("autoMoods")):
            return
        self._autofetch_running = True
        self._autofetch_stop.clear()
        L = self.library
        retry = 30 * 864e5
        offline = [0]

        def misses(name):
            return read_json(os.path.join(self.cfg, "cache", name + ".json"), {}) or {}

        def step(job, items, fn, pace, miss_name, id_of):
            if not items or self._autofetch_stop.is_set():
                return
            miss = misses(miss_name)
            todo = [x for x in items if not miss.get(id_of(x), 0) > now_ms() - retry]
            dirty = 0
            for i, x in enumerate(todo):
                if self._autofetch_stop.is_set() or offline[0] >= 3:
                    break
                self.autofetch_status = "%s %d/%d" % (job, i + 1, len(todo))
                status(self.autofetch_status)
                try:
                    ok = fn(x)
                    offline[0] = 0
                    if not ok:
                        miss[id_of(x)] = now_ms()
                except (NetError, OSError, ValueError) as e:
                    if any(w in str(e).lower() for w in ("name or service", "getaddrinfo", "timed out", "unreachable",
                                                          "no connection", "temporary failure", "nodename")):
                        offline[0] += 1
                    miss[id_of(x)] = now_ms() - retry + 864e5  # try again tomorrow
                dirty += 1
                if dirty >= 10:
                    dirty = 0
                    write_json(os.path.join(self.cfg, "cache", miss_name + ".json"), miss)
                time.sleep(pace)
            write_json(os.path.join(self.cfg, "cache", miss_name + ".json"), miss)

        try:
            if S.get("autoArt"):
                seen, albums = set(), []
                has_art = {}
                for s in L.songs:
                    if s.t.get("pic") or s.cv or s.artCache or s.artOverride:
                        has_art[s.albumKey] = True
                for s in L.songs:
                    if s.albumKey in seen or s.album == "Unknown album" or has_art.get(s.albumKey):
                        continue
                    seen.add(s.albumKey)
                    albums.append(s)
                got = [0]

                def art(s):
                    ok = fetch_album_art(self.cfg, s)
                    if ok:
                        L.art_index.add("art/" + hash16(s.albumKey) + ".jpg")
                        got[0] += 1
                        if got[0] % 8 == 0:
                            changed()
                    return ok
                step("Finding covers", albums, art, 0.5, "artmiss", lambda s: hash16(s.albumKey))
                if got[0]:
                    changed()
            if S.get("autoLyrics"):
                have = set(os.listdir(os.path.join(self.cfg, "lyrics")))
                songs = [s for s in L.songs if not s.t.get("hasLyrics") and hash16(s.key) + ".json" not in have and s.dur > 45]
                step("Downloading lyrics", songs, lambda s: bool(self.lyrics(s, force=True, only="lrclib")), 1.2, "lyrmiss",
                     lambda s: hash16(s.key))
            if S.get("autoMoods"):
                songs = [s for s in L.songs if not s.moods and s.artist != "Unknown artist"]
                found = [0]

                def mood(s):
                    m = fetch_moods(s, S)
                    if not m:
                        return False
                    self.state.edit_meta(s.key, {"mood": "; ".join(m)}, "online")
                    found[0] += 1
                    if found[0] % 10 == 0:
                        changed()
                    return True
                step("Finding moods", songs, mood, 0.2, "moodmiss", lambda s: hash16(s.key))
                if found[0]:
                    changed()
        finally:
            self._autofetch_running = False
            self.autofetch_status = ""
            status("")

    def stop_autofetch(self):
        self._autofetch_stop.set()

    def close(self, wait=2.0):
        """Stop everything this app started (downloads, analysis, fetching, the sync server).
        Returns True when every background job has finished within `wait` seconds."""
        self.link.stop()
        self.podcasts.stop_all()
        if self.analysis.running is not None:
            self.analysis.running.set()
        self.stop_autofetch()
        if self.sync_server:
            self.sync_server.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
        end = time.monotonic() + wait
        for t in list(getattr(self.pool, "_threads", ())):
            t.join(max(0.0, end - time.monotonic()))
        return not any(t.is_alive() for t in getattr(self.pool, "_threads", ()))
