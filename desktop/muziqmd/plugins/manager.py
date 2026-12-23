"""The plugins you've added: where they live, which are on, starting and stopping them, and what they
add to MuZiqMD (pages, actions, sources, themes, styles), kept here so the window (or the terminal
player) can show it and so all of it goes away again when a plugin is turned off.

Plugins run inside MuZiqMD with all its access: a plugin that goes wrong is caught where it can be
(its start, its handlers) and shown in Settings → Plugins, and MuZiqMD carries on. One that took
MuZiqMD down while starting is turned off the next time (see load_all)."""
import importlib.util
import json
import os
import shutil
import sys
import time
import traceback
import types
import urllib.parse

from . import package
from .package import API_VERSION, PluginError

EVENTS = ("ready", "track", "playing", "position", "listened", "library", "like", "rating", "queue", "quit")
MAX_TRACKS = 20000      # tracks from sources kept in mind (to play them when asked)


class Registration:
    """Something a plugin added: a page, an action, a source, a theme or a style."""
    def __init__(self, owner, key, **kw):
        self.owner, self.key = owner, key
        self.__dict__.update(kw)


class Loaded:
    def __init__(self, manifest, folder):
        self.manifest, self.folder = manifest, folder
        self.module = None
        self.app = None
        self.started = 0.0


class PluginManager:
    KINDS = ("page", "action", "source", "theme", "style", "icon")

    def __init__(self, core, version, platform="desktop", host=None, player=None):
        self.core, self.version, self.platform = core, version, platform
        self.host = host                     # the window's side of things (gui.GuiHost), or None
        self.player = player
        self.dir = os.path.join(core.data, "plugins")
        self.data_root = os.path.join(core.data, "plugin-data")
        self.loaded = {}                     # id -> Loaded
        self.problems = {}                   # id -> what's wrong (couldn't start, incompatible…)
        self.errors = {}                     # id -> [recent errors while running]
        self.listeners = {e: [] for e in EVENTS}
        self.reg = {k: {} for k in self.KINDS}
        self.changed = []                    # callbacks(kind) when what plugins add changes
        self.notice = ""                     # said once at start (a plugin turned off after a crash…)
        self.marker = os.path.join(core.cfg, "plugins-starting.json")
        self.tracks = {}                     # song key -> track dict, for songs from plugins' sources
        self.is_ready = False                # the window is up ("ready" was sent)
        from ..core import sources
        sources.RESOLVERS["plugin"] = self.resolve

    # ---------------- what's installed ----------------
    def state(self):
        st = self.core.settings.get("plugins")
        return st if isinstance(st, dict) else {}

    def _save_state(self, st):
        self.core.settings.save(plugins=st)

    def installed(self):
        """[(manifest or None, folder, problem)] for every plugin folder, by name."""
        out = []
        if not os.path.isdir(self.dir):
            return out
        for name in sorted(os.listdir(self.dir)):
            folder = os.path.join(self.dir, name)
            if name.startswith(".") or name.endswith(".old") or not os.path.isdir(folder):
                continue
            try:
                m = package.read_installed(folder, self.version)
                if m["id"] != name:
                    raise PluginError("its folder doesn't match its id")
                out.append((m, folder, None))
            except PluginError as e:
                out.append((None, folder, str(e)))
        out.sort(key=lambda t: ((t[0] or {}).get("name") or os.path.basename(t[1])).lower())
        return out

    def manifest(self, pid):
        lp = self.loaded.get(pid)
        if lp:
            return lp.manifest
        for m, _, _ in self.installed():
            if m and m["id"] == pid:
                return m
        return None

    def is_on(self, pid):
        return bool(self.state().get(pid, {}).get("on", True))

    def runs_here(self, m):
        """Does this plugin have a part for this platform?"""
        if self.platform == "tui":
            return bool(m["desktop"] and m["tui"])
        return bool(m["desktop"] or m["themes"])

    # ---------------- starting ----------------
    def load_all(self, safe=False):
        """Start every plugin that's on. safe: none (safe mode). A plugin that was starting when
        MuZiqMD last closed unexpectedly is turned off now, and you're told."""
        crashed = None
        try:
            with open(self.marker, encoding="utf-8") as fh:
                crashed = (json.load(fh) or {}).get("id")
        except (OSError, ValueError):
            pass
        if crashed:
            st = self.state()
            st.setdefault(crashed, {})["on"] = False
            self._save_state(st)
            m = self.manifest(crashed)
            self.notice = ("MuZiqMD closed while the plugin “%s” was starting, so it's been turned off. "
                           "Turn it on again in Settings → Plugins." % ((m or {}).get("name") or crashed))
            self._clear_marker()
        if safe:
            return
        for m, folder, problem in self.installed():
            if m is None:
                self.problems[os.path.basename(folder)] = problem
                continue
            if self.is_on(m["id"]) and self.runs_here(m):
                self.load(m["id"])

    def _set_marker(self, pid):
        try:
            with open(self.marker, "w", encoding="utf-8") as fh:
                json.dump({"id": pid, "at": time.time()}, fh)
        except OSError:
            pass

    def _clear_marker(self):
        try:
            os.remove(self.marker)
        except OSError:
            pass

    def load(self, pid):
        """Start one plugin. True if it's running."""
        if pid in self.loaded:
            return True
        folder = os.path.join(self.dir, pid)
        try:
            m = package.read_installed(folder, self.version)
        except PluginError as e:
            self.problems[pid] = str(e)
            return False
        if not self.runs_here(m):
            return False
        from .api import PluginApp
        lp = Loaded(m, folder)
        lp.app = PluginApp(self, m, folder)
        self.loaded[pid] = lp
        self.problems.pop(pid, None)
        self._set_marker(pid)
        try:
            for t in m["themes"]:
                lp.app.add_theme(dict(t))
            if m["desktop"]:
                lp.module = self._import(m, folder)
                setup = getattr(lp.module, "setup", None)
                if callable(setup):
                    setup(lp.app)
            lp.started = time.time()
            return True
        except (Exception, SystemExit) as e:  # noqa: BLE001 - a plugin mustn't take MuZiqMD down
            self.problems[pid] = "Couldn't start: %s" % _short(e)
            self.fail(pid, "starting", e)
            self.unload(pid, quiet=True)
            return False
        finally:
            self._clear_marker()

    def _import(self, m, folder):
        """The plugin's Python part, as a package of its own (muzplugin_<id>): its entry file's folder is
        the package, so it can import its other files (from . import helper), and a lib/ folder next
        to it is on the path for what it brings along."""
        entry = os.path.join(folder, *m["desktop"].split("/"))
        base = os.path.dirname(entry)
        pkg = "muzplugin_" + "".join(c if c.isalnum() else "_" for c in m["id"])
        self._forget_modules(pkg)
        mod_pkg = types.ModuleType(pkg)
        mod_pkg.__path__ = [base]
        mod_pkg.__file__ = os.path.join(base, "__init__.py")
        sys.modules[pkg] = mod_pkg
        lib = os.path.join(base, "lib")
        if os.path.isdir(lib) and lib not in sys.path:
            sys.path.append(lib)
        name = pkg + "." + os.path.splitext(os.path.basename(entry))[0]
        spec = importlib.util.spec_from_file_location(name, entry)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    @staticmethod
    def _forget_modules(pkg):
        for k in [k for k in sys.modules if k == pkg or k.startswith(pkg + ".")]:
            sys.modules.pop(k, None)

    def unload(self, pid, quiet=False):
        """Stop a plugin: its teardown(app) if it has one, then everything it added goes away."""
        lp = self.loaded.pop(pid, None)
        if lp is None:
            return
        td = getattr(lp.module, "teardown", None) if lp.module else None
        if callable(td):
            try:
                td(lp.app)
            except Exception as e:  # noqa: BLE001
                self.fail(pid, "stopping", e)
        lp.app._dispose()
        for kind in self.KINDS:
            gone = [k for k, r in self.reg[kind].items() if r.owner == pid]
            for k in gone:
                del self.reg[kind][k]
            if gone:
                self._changed(kind)
        for ev in self.listeners:
            self.listeners[ev] = [(o, fn) for o, fn in self.listeners[ev] if o != pid]
        if lp.module is not None:
            self._forget_modules("muzplugin_" + "".join(c if c.isalnum() else "_" for c in pid))

    def unload_all(self):
        self.emit("quit")
        for pid in list(self.loaded):
            self.unload(pid)

    # ---------------- turning on and off, adding, removing ----------------
    def set_on(self, pid, on):
        if on:
            self.notice = ""
        st = self.state()
        st.setdefault(pid, {})["on"] = bool(on)
        self._save_state(st)
        if on:
            return self.load(pid)
        self.unload(pid)
        return True

    def preview(self, path):
        """A plugin file's manifest, checked (PluginError if it can't be installed)."""
        return package.read_file(path, self.version)

    def install(self, path):
        """Add (or update) a plugin from its file and start it (it's on). Its manifest."""
        m = package.read_file(path, self.version)
        was = m["id"] in self.loaded
        if was:
            self.unload(m["id"])
        m = package.install(path, self.dir, self.version)
        st = self.state()
        st.setdefault(m["id"], {})["on"] = True
        st[m["id"]]["version"] = m["version"]
        self._save_state(st)
        self.problems.pop(m["id"], None)
        self.errors.pop(m["id"], None)
        if self.runs_here(m):
            self.load(m["id"])
        self._changed("installed")
        return m

    def remove(self, pid, keep_data=False):
        self.unload(pid)
        shutil.rmtree(os.path.join(self.dir, pid), ignore_errors=True)
        if not keep_data:
            shutil.rmtree(os.path.join(self.data_root, pid), ignore_errors=True)
        st = self.state()
        st.pop(pid, None)
        self._save_state(st)
        self.problems.pop(pid, None)
        self.errors.pop(pid, None)
        self._changed("installed")

    # ---------------- a plugin's settings ----------------
    def setting(self, pid, key):
        m = self.manifest(pid) or {}
        dflt = next((s.get("default") for s in m.get("settings") or [] if s["key"] == key), None)
        return (self.state().get(pid, {}).get("settings") or {}).get(key, dflt)

    def set_setting(self, pid, key, value):
        st = self.state()
        st.setdefault(pid, {}).setdefault("settings", {})[key] = value
        self._save_state(st)
        lp = self.loaded.get(pid)
        if lp:
            for fn in list(lp.app.settings._watch):
                self.call(pid, fn, key, value)

    # ---------------- what plugins add ----------------
    def register(self, kind, owner, key, **kw):
        self.reg[kind][key] = Registration(owner, key, **kw)
        self._changed(kind)

    def unregister(self, kind, key):
        if self.reg[kind].pop(key, None) is not None:
            self._changed(kind)

    def _changed(self, kind):
        for fn in list(self.changed):
            try:
                fn(kind)
            except Exception:  # noqa: BLE001
                traceback.print_exc()

    # ---------------- events and errors ----------------
    def listen(self, owner, event, fn):
        if event not in self.listeners:
            raise ValueError("MuZiqMD has no event “%s” (there are: %s)" % (event, ", ".join(EVENTS)))
        self.listeners[event].append((owner, fn))
        if event == "ready" and self.is_ready and self.host:
            self.host.in_gui(lambda: owner in self.loaded and self.call(owner, fn))

        def off():
            self.listeners[event] = [(o, f) for o, f in self.listeners[event] if f is not fn]
        return off

    def emit(self, event, *args):
        if event == "ready":
            self.is_ready = True
        for owner, fn in list(self.listeners.get(event, ())):
            self.call(owner, fn, *args)

    # ---------------- songs from plugins ----------------
    def make_song(self, pid, sid, track):
        """A Song for a track from a plugin's source (see PluginApp.add_source)."""
        from ..core.library import Song
        if isinstance(track, str):
            track = {"id": track}
        if not isinstance(track, dict):
            raise ValueError("a track is a dict with at least an id")
        tid = str(track.get("id") or track.get("url") or "")
        if not tid:
            raise ValueError("a track needs an id")
        key = "plugin|%s|%s|%s" % (pid, sid, tid)
        reg = self.reg["source"].get("%s:%s" % (pid, sid))
        url = track.get("url")
        if url and not (reg and reg.resolve):
            p = url if "://" in url or os.path.isabs(url) else os.path.join(self.dir, pid, *url.split("/"))
            if p.startswith("file://"):
                p = urllib.parse.unquote(urllib.parse.urlsplit(p).path)
        else:
            p = "plugin:%s/%s/%s" % (pid, sid, urllib.parse.quote(tid, safe=""))
        s = Song(p=p, r="", s=0, m=0, a=0, t={}, cv=None)
        s.url, s.remote, s.podcast, s.book = p, True, False, False
        s.video = bool(track.get("video"))
        s.title = str(track.get("title") or tid)
        s.artist = s.albumArtist = str(track.get("artist") or "")
        if track.get("album_artist"):
            s.albumArtist = str(track["album_artist"])
        s.album = str(track.get("album") or "")
        s.artists = [s.artist] if s.artist else []
        s.key = key
        s.albumKey = "plugin|%s|%s|%s" % (pid, sid, s.album or s.title)
        s.edited = False
        s.genre = str(track.get("genre") or "")
        s.genres = [s.genre] if s.genre else []
        s.mood, s.moods = "", []
        try:
            s.year = int(track.get("year") or 0)
        except (TypeError, ValueError):
            s.year = 0
        s.track = int(track.get("track") or 0) if str(track.get("track") or "0").isdigit() else 0
        s.disc = s.bpm = s.trackTotal = s.discTotal = 0
        try:
            s.dur = float(track.get("duration") or 0)
        except (TypeError, ValueError):
            s.dur = 0.0
        s.file, s.dir, s.ext = s.title, "", ""
        img = track.get("image")
        if img and "://" not in img:      # a picture inside the plugin
            img = "file://" + os.path.join(self.dir, pid, *img.split("/")).replace(os.sep, "/")
        s.image = img or None
        s.host = reg.name if reg else ""
        s.codec, s.composer, s.comment, s.compilation, s.lossless = "", "", "", False, False
        s.artOverride = s.artCache = None
        s._search = None
        self.tracks.pop(key, None)
        self.tracks[key] = dict(track)
        while len(self.tracks) > MAX_TRACKS:
            self.tracks.pop(next(iter(self.tracks)))
        return s

    def resolve(self, src):
        """Where a "plugin:<plugin>/<source>/<track>" song plays from (asked just before it plays)."""
        rest = src[len("plugin:"):]
        try:
            pid, sid, tid = rest.split("/", 2)
        except ValueError:
            raise ValueError("this song's address is broken: %s" % src) from None
        tid = urllib.parse.unquote(tid)
        reg = self.reg["source"].get("%s:%s" % (pid, sid))
        m = self.manifest(pid) or {}
        name = m.get("name") or pid
        if reg is None:
            raise ValueError("this song comes from the plugin “%s”, which isn't on" % name)
        track = self.tracks.get("plugin|%s|%s|%s" % (pid, sid, tid)) or {"id": tid}
        url = track.get("url")
        if reg.resolve:
            try:
                url = reg.resolve(track)
            except Exception as e:  # noqa: BLE001
                self.fail(pid, "resolve", e)
                raise ValueError("“%s” couldn't play this: %s" % (name, _short(e))) from e
        if isinstance(url, dict):
            url = url.get("url")
        if not url:
            raise ValueError("“%s” didn't say where this song plays from" % name)
        url = str(url)
        if url.startswith("file://"):
            return urllib.parse.unquote(urllib.parse.urlsplit(url).path)
        if "://" not in url and not os.path.isabs(url):
            return os.path.join(self.dir, pid, *url.split("/"))
        return url

    def actions(self, where, songs=None):
        """[(title, icon, fn)] of plugins' actions for a place (fn takes nothing: songs are bound). (fn also
        takes whatever a button or menu item passes when it's clicked, and ignores it.)"""
        out = []
        for r in list(self.reg["action"].values()):
            if r.where != where:
                continue
            if where == "song" and r.when is not None and not self.call(r.owner, r.when, list(songs or [])):
                continue
            if where == "song":
                out.append((r.title, r.icon, lambda *_, r=r: self.call(r.owner, r.run, list(songs or []))))
            else:
                out.append((r.title, r.icon, lambda *_, r=r: self.call(r.owner, r.run)))
        return out

    def owned(self, kind, pid):
        return [r for r in self.reg[kind].values() if r.owner == pid]

    def call(self, owner, fn, *args, **kw):
        """Run a plugin's function: if it goes wrong, it's noted against the plugin and MuZiqMD carries on."""
        try:
            return fn(*args, **kw)
        except Exception as e:  # noqa: BLE001
            self.fail(owner, getattr(fn, "__name__", "a handler"), e)
            return None

    def fail(self, pid, where, e):
        msg = "%s: %s" % (where, _short(e))
        tb = "".join(traceback.format_exception(type(e), e, e.__traceback__))
        lst = self.errors.setdefault(pid, [])
        lst.append({"at": time.time(), "msg": msg, "trace": tb})
        del lst[:-20]
        print("[plugin %s] %s" % (pid, msg), file=sys.stderr)
        try:
            from ..core import crashlog
            crashlog.log("plugin %s: %s" % (pid, msg))
        except Exception:  # noqa: BLE001
            pass
        self._changed("errors")

    def info(self):
        """Everything for Settings → Plugins: [{manifest, folder, on, running, problem, errors}]."""
        out = []
        for m, folder, problem in self.installed():
            pid = m["id"] if m else os.path.basename(folder)
            out.append({"id": pid, "manifest": m, "folder": folder, "on": self.is_on(pid),
                        "running": pid in self.loaded, "problem": problem or self.problems.get(pid),
                        "errors": list(self.errors.get(pid, [])), "here": bool(m and self.runs_here(m))})
        return out


def _short(e):
    s = str(e) or type(e).__name__
    return s if len(s) < 300 else s[:300] + "…"


API = API_VERSION
