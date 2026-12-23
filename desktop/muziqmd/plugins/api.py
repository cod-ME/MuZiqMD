"""What a plugin's Python part gets: setup(app) is called with a PluginApp when it starts.

Everything a plugin adds through app goes away by itself when the plugin is turned off or removed.
app.ctx, app.core and app.window are MuZiqMD itself, for anything the API doesn't cover: a plugin
can change anything (that's also why MuZiqMD asks before installing one). The same names exist on
Android, in JavaScript (docs/plugins.md)."""
import json
import os
import threading
import urllib.parse

from .package import API_VERSION


class Response:
    """What app.fetch() got: status, headers, text, content (bytes), json()."""
    def __init__(self, status, content, headers=None, url=""):
        self.status, self.content, self.headers, self.url = status, content, headers or {}, url

    @property
    def ok(self):
        return 200 <= self.status < 300

    @property
    def text(self):
        return self.content.decode("utf-8", "replace") if isinstance(self.content, bytes) else str(self.content)

    def json(self):
        return json.loads(self.text)

    def __repr__(self):
        return "<Response %d %s>" % (self.status, self.url)


class Settings:
    """The plugin's own settings (the ones in its plugin.json show in Settings → Plugins)."""
    def __init__(self, app):
        self._app = app
        self._watch = []

    def get(self, key, default=None):
        v = self._app._m.setting(self._app.id, key)
        return default if v is None else v

    def set(self, key, value):
        self._app._m.set_setting(self._app.id, key, value)

    def all(self):
        m = self._app.manifest
        return {s["key"]: self.get(s["key"]) for s in m.get("settings") or []}

    def on_change(self, fn):
        """fn(key, value) when one of its settings changes."""
        self._watch.append(fn)
        return lambda: self._watch.remove(fn) if fn in self._watch else None


class Storage:
    """A small JSON store of the plugin's own (kept in its data folder, kept when it's updated)."""
    def __init__(self, path):
        self.path = path
        self._data = None
        self._lock = threading.Lock()

    def _load(self):
        if self._data is None:
            try:
                with open(self.path, encoding="utf-8") as fh:
                    self._data = json.load(fh)
            except (OSError, ValueError):
                self._data = {}
        return self._data

    def get(self, key, default=None):
        with self._lock:
            return self._load().get(key, default)

    def set(self, key, value):
        with self._lock:
            self._load()[key] = value
            self._save()

    def delete(self, key):
        with self._lock:
            if self._load().pop(key, None) is not None:
                self._save()

    def all(self):
        with self._lock:
            return dict(self._load())

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self._data, fh, ensure_ascii=False)
        os.replace(tmp, self.path)


class PlayerApi:
    """What plays. Songs are MuZiqMD's Song objects (from app.library or app.make_song)."""
    def __init__(self, app):
        self._app = app

    @property
    def _p(self):
        return self._app._m.player

    def current(self):
        return self._p.current if self._p else None

    def playing(self):
        return bool(self._p and self._p.playing)

    def position(self):
        return float(self._p.position or 0) if self._p else 0.0

    def duration(self):
        return float(self._p.duration or 0) if self._p else 0.0

    def queue(self):
        """The songs still to come."""
        return list(self._p.up_next()) if self._p else []

    def _gui(self, fn):
        self._app.in_gui(fn)

    def play(self):
        self._gui(lambda: self._p.play())

    def pause(self):
        self._gui(lambda: self._p.pause())

    def toggle(self):
        self._gui(lambda: self._p.toggle())

    def next(self):
        self._gui(lambda: self._p.next())

    def prev(self):
        self._gui(lambda: self._p.prev())

    def seek(self, seconds):
        self._gui(lambda: self._p.seek(float(seconds)))

    def set_volume(self, v):
        self._gui(lambda: self._p.set_volume(float(v)))

    def play_songs(self, songs, index=0, shuffle=False, label=""):
        songs = [self._app._as_song(s) for s in songs]
        self._gui(lambda: self._p.play_list(songs, index, shuffle, label or self._app.manifest["name"]))

    def play_next(self, songs):
        songs = [self._app._as_song(s) for s in songs]
        self._gui(lambda: self._p.play_next(songs))

    def add_to_queue(self, songs):
        songs = [self._app._as_song(s) for s in songs]
        self._gui(lambda: self._p.add_to_queue(songs))


class LibraryApi:
    """Your music: songs, likes, ratings, plays and playlists."""
    def __init__(self, app):
        self._app = app
        self._core = app._m.core

    def songs(self):
        return list(self._core.library.songs)

    def everything(self):
        """Songs, podcast episodes and audiobooks."""
        return list(self._core.library.all_songs)

    def find(self, key):
        return self._core.library.by_key.get(key)

    def search(self, text, limit=200):
        from ..core.library import filter_songs
        return filter_songs(self._core.library.songs, text, self._core.library)[:limit]

    def stats(self, song):
        """{plays, skips, secs, first, last, fav, rating} for a song (or its key)."""
        k = song if isinstance(song, str) else song.key
        return dict(self._core.state.song_stat(k))

    def like(self, song, on=True):
        k = song if isinstance(song, str) else song.key
        self._app.in_gui(lambda: self._core.state.set_fav(k, bool(on)))

    def rate(self, song, stars):
        k = song if isinstance(song, str) else song.key
        self._app.in_gui(lambda: self._core.state.set_rating(k, stars))

    def playlists(self):
        return self._core.state.list_playlists()

    def playlist_songs(self, playlist):
        return self._core.library.playlist_songs(playlist)

    def history(self):
        """Every listen, oldest first: [{k (song key), ts (ms), d (seconds), full, m (title, artist…)}]."""
        return [dict(e) for e in getattr(self._core.state, "plays", []) or []]


class PluginApp:
    def __init__(self, mgr, manifest, folder):
        self._m = mgr
        self.id = manifest["id"]
        self.manifest = manifest
        self.name = manifest["name"]
        self.version = manifest["version"]
        self.muziqmd = mgr.version            # this MuZiqMD's version
        self.api = API_VERSION
        self.platform = mgr.platform          # "desktop" (the window) or "tui" (the terminal player)
        self.dir = folder
        self.data_dir = os.path.join(mgr.data_root, self.id)
        self.settings = Settings(self)
        self.storage = Storage(os.path.join(self.data_dir, "storage.json"))
        self.player = PlayerApi(self)
        self.library = LibraryApi(self)
        self._cleanup = []
        self._keys = []                       # (kind, key) it registered
        self._alive = True

    # ---- MuZiqMD itself (full access) ----
    @property
    def core(self):
        return self._m.core

    @property
    def ctx(self):
        return getattr(self._m.host, "ctx", None)

    @property
    def window(self):
        c = self.ctx
        return getattr(c, "win", None) if c else None

    def path(self, *parts):
        """A file inside the plugin's folder."""
        return os.path.join(self.dir, *parts)

    def data_path(self, *parts):
        """A file in the plugin's own data folder (made if needed; kept when the plugin is updated)."""
        os.makedirs(self.data_dir, exist_ok=True)
        return os.path.join(self.data_dir, *parts)

    # ---- talking ----
    def log(self, *parts):
        import sys
        print("[plugin %s]" % self.id, *parts, file=sys.stderr, flush=True)

    def toast(self, text, ms=3500):
        """A short message at the bottom of the window (the status line in the terminal player)."""
        self._m.host and self._m.host.toast(str(text), ms)

    # ---- events ----
    def on(self, event, fn):
        """Call fn when something happens. Returns a function that stops it.
        ready ()                      MuZiqMD's window is up (right away if it already is)
        track (song)                  a song started (song may be None: nothing to play)
        playing (bool)                playing or paused
        position (seconds, length)    about once a second while playing
        listened (song, seconds, to_the_end)   a listen finished
        library ()                    songs were added, removed or changed
        like (song key, on)           a song was liked or unliked
        rating (song key, stars)      a song was rated
        queue ()                      what's coming up changed
        quit ()                       MuZiqMD is closing (or the plugin is being turned off)"""
        off = self._m.listen(self.id, event, fn)
        self._cleanup.append(off)
        return off

    # ---- what it adds ----
    def _reg(self, kind, key, **kw):
        self._m.register(kind, self.id, key, app=self, **kw)
        self._keys.append((kind, key))

    def add_page(self, id, title, build, icon="plugin", sidebar=True):
        """A page of its own, in the sidebar (sidebar=False: only through app.open_page). build(app) makes
        its QWidget each time the page opens."""
        self._reg("page", "%s:%s" % (self.id, id), id=id, title=str(title), build=build, icon=icon,
                  sidebar=bool(sidebar))

    def open_page(self, id):
        self._m.host and self._m.host.go("plugin/%s:%s" % (self.id, id))

    def add_action(self, id, title, run, where="song", icon="plugin", when=None):
        """An action. where="song": in the menu of songs (run(songs); when(songs) -> bool shows it only
        for some). where="tools": a button by the plugin in Settings → Plugins (run())."""
        if where not in ("song", "tools"):
            raise ValueError("an action goes where='song' or where='tools'")
        self._reg("action", "%s:%s" % (self.id, id), id=id, title=str(title), run=run, where=where, icon=icon,
                  when=when)

    def add_source(self, source=None, **kw):
        """Somewhere songs come from: a streaming service, a server, a radio… It gets a page of its own
        with a search box (and a list to start with, if it has browse()).
            id, name, icon
            search(text) -> [track]        what it finds (runs in the background)
            browse() -> [track]            what its page shows before you search (optional)
            resolve(track) -> address      where a track plays from, asked just before it plays: an
                                           http(s) address or a file (optional when tracks have a "url")
        A track is a dict: id (required), title, artist, album, duration (seconds), image (a picture's
        address), url, year, genre — and anything else the plugin wants to keep with it."""
        d = dict(kw)
        if source is not None:
            for k in ("id", "name", "icon", "search", "browse", "resolve"):
                if k not in d and (isinstance(source, dict) and k in source or hasattr(source, k)):
                    d[k] = source[k] if isinstance(source, dict) else getattr(source, k)
        if not d.get("id") or not callable(d.get("search")):
            raise ValueError("a source needs an id and a search(text) function")
        sid = str(d["id"])
        self._reg("source", "%s:%s" % (self.id, sid), id=sid, name=str(d.get("name") or sid),
                  icon=d.get("icon") or "cloud", search=d["search"], browse=d.get("browse"), resolve=d.get("resolve"))
        return sid

    def make_song(self, track, source=None):
        """A Song MuZiqMD can play, list and like from a track (see add_source). source: the source's id
        (the first one the plugin added, if not given)."""
        if source is None:
            source = next((r.id for r in self._m.reg["source"].values() if r.owner == self.id), "x")
        return self._m.make_song(self.id, str(source), track)

    def _as_song(self, s):
        return self.make_song(s) if isinstance(s, dict) else s

    def add_theme(self, theme):
        """A look in Settings → Look: {id, label, light, colors{bg, bg2, surface, surface2, line, text, muted,
        faint}, accent, font{family, file}, qss (a file of extra style sheet)}."""
        self._m.host and self._m.host.add_theme(self, theme)
        self._keys.append(("theme", "%s:%s" % (self.id, theme.get("id") or "theme")))

    def add_style(self, qss):
        """More Qt style sheet for every look ({{accent}}, {{bg}}, {{text}}… are filled in). A file in the
        plugin works too: app.add_style(open(app.path("style.qss")).read())."""
        key = "%s:%d" % (self.id, len(self._keys))
        self._reg("style", key, qss=str(qss))
        return lambda: self._m.unregister("style", key)

    def add_icon(self, name, svg):
        """Add an icon (for pages, actions, sources), or replace one of MuZiqMD's: an icon pack. svg: the
        inside of a 24×24 stroked SVG, or a whole <svg>, or a .svg file in the plugin."""
        if isinstance(svg, str) and svg.lower().endswith(".svg") and "<" not in svg:
            with open(svg if os.path.isabs(svg) else self.path(svg), encoding="utf-8") as fh:
                svg = fh.read()
        self._reg("icon", name, svg=svg)

    # ---- the internet, threads and timers ----
    def fetch(self, url, method="GET", headers=None, body=None, json_body=None, timeout=20):
        """An HTTP request (blocks: use it from run_bg, a search or a resolve). -> Response."""
        from ..core import online
        h = dict(headers or {})
        if json_body is not None:
            body = json.dumps(json_body)
            h.setdefault("Content-Type", "application/json")
        if isinstance(body, dict):
            body = urllib.parse.urlencode(body)
            h.setdefault("Content-Type", "application/x-www-form-urlencoded")
        status, content = online.request(url, method=method, headers=h, body=body, timeout=timeout, raw=True)
        return Response(status, content, url=url)

    def run_bg(self, fn, done=None, error=None):
        """Run fn() away from the window (it may take long); done(result) / error(exception) come back in it."""
        h = self._m.host

        def job():
            try:
                r = fn()
            except Exception as e:  # noqa: BLE001
                if error:
                    self.in_gui(lambda err=e: self._m.call(self.id, error, err))
                else:
                    self._m.fail(self.id, "a background job", e)
                return
            if done and self._alive:
                self.in_gui(lambda: self._m.call(self.id, done, r))
        if h is None:
            return self.core.pool.submit(job)
        return h.run_bg(job)

    def in_gui(self, fn):
        """Run fn where the window lives (Qt widgets can only be touched there)."""
        h = self._m.host
        if h is None:
            fn()
        else:
            h.in_gui(lambda: self._alive and self._m.call(self.id, fn))

    def later(self, seconds, fn, repeat=False):
        """fn() after a while (every so often with repeat=True). Returns a function that stops it."""
        h = self._m.host
        if h is None:
            t = threading.Timer(seconds, fn)
            t.daemon = True
            t.start()
            stop = t.cancel
        else:
            stop = h.later(seconds, lambda: self._alive and self._m.call(self.id, fn), repeat)
        self._cleanup.append(stop)
        return stop

    def on_unload(self, fn):
        """fn() when the plugin stops (turned off, removed, updated or MuZiqMD closing)."""
        self._cleanup.append(fn)

    def _dispose(self):
        self._alive = False
        for fn in reversed(self._cleanup):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass
        self._cleanup = []
        if self._m.host:
            self._m.host.plugin_gone(self)
